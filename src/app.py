import io
import json
import time
import pandas as pd
from PIL import Image
from pypdf import PdfReader
import pytesseract
import requests
import streamlit as st
from agents import responder_com_roteamento
from database import (
    atualizar_renda_usuario,
    criar_usuario,
    indexar_documento_usuario,
    inicializar_seed,
    inserir_transacao,
    listar_usuarios,
)
from gerar_base_ia_completa import gerar_base_completa

# ============ CONFIGURAÇÃO ============
st.set_page_config(
    page_title="Lume Tally — Assistente Financeiro", page_icon="💡", layout="wide"
)
OLLAMA_URL = "http://localhost:11434/api/generate"
MODELO = "qwen2.5:7b"

# Inicializa banco (seed demo) e garante base de mercado atualizada 1x por dia
if "db_inicializado" not in st.session_state:
  try:
    inicializar_seed()
    gerar_base_completa(forcar=False)
    st.session_state.db_inicializado = True
  except Exception as e:
    st.error(
        "Não foi possível conectar ao PostgreSQL. Verifique se o Docker"
        f" (`docker compose up -d`) está rodando. Detalhe: {e}"
    )
    st.stop()


# ============ EXTRAÇÃO DE ARQUIVOS (PDF / IMAGEM) ============
def extrair_texto_arquivo(uploaded_file) -> str:
  if uploaded_file is None:
    return ""
  if uploaded_file.type == "application/pdf":
    leitor = PdfReader(io.BytesIO(uploaded_file.read()))
    return "\n".join(pagina.extract_text() or "" for pagina in leitor.pages)
  if uploaded_file.type.startswith("image/"):
    imagem = Image.open(io.BytesIO(uploaded_file.read()))
    return pytesseract.image_to_string(imagem, lang="por")
  return ""


# ============ EXTRAÇÃO AUTOMÁTICA DE LANÇAMENTOS DO CHAT ============
def extrair_e_persistir_lancamentos(
    usuario_id: int, mensagem_usuario: str
) -> list[str]:
  prompt_extracao = f"""Analise a mensagem do usuário abaixo e extraia APENAS valores financeiros reais que ele esteja declarando como renda recebida ou gasto realizado.
Se a mensagem for apenas uma pergunta ou dúvida (sem declarar valores novos), retorne {{"renda": null, "transacoes": []}}.

Categorias permitidas para despesas: "Alimentação" (supermercado/feira), "Delivery", "Moradia", "Transporte", "Lazer", "Saúde", "Educação", "Contas Fixas", "Outros".

Retorne APENAS JSON válido no formato:
{{
  "renda": null ou numero_float,
  "transacoes": [
    {{"tipo": "despesa", "categoria": "Categoria", "descricao": "Descrição curta", "valor": 0.00}}
  ]
}}

Mensagem do usuário: "{mensagem_usuario}" """

  try:
    r = requests.post(
        OLLAMA_URL,
        json={
            "model": MODELO,
            "prompt": prompt_extracao,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.0},
        },
        timeout=30,
    )
    r.raise_for_status()
    dados = json.loads(r.json()["response"])
    registrados = []

    if dados.get("renda") and float(dados["renda"]) > 0:
      valor_renda = float(dados["renda"])
      atualizar_renda_usuario(usuario_id, valor_renda)
      registrados.append(f"Renda atualizada: R$ {valor_renda:.2f}")

    for t in dados.get("transacoes", []):
      valor = float(t.get("valor", 0))
      if valor > 0:
        inserir_transacao(
            usuario_id=usuario_id,
            origem="chat",
            tipo=t.get("tipo", "despesa"),
            categoria=t.get("categoria", "Outros"),
            descricao=t.get("descricao", "Lançamento via chat"),
            valor=valor,
        )
        registrados.append(
            f"{t.get('categoria')}: {t.get('descricao')} (R$ {valor:.2f})"
        )
    return registrados
  except Exception:
    return []


# ============ INTERFACE STREAMLIT ============
st.title("💡 Lume Tally — Controle de Gastos & Educação Financeira")
st.caption(
    "Arquitetura Multi-Agente Local-First com PostgreSQL + pgvector, BCB, Open"
    " Finance & Ollama (qwen2.5:7b)"
)

if "mensagens" not in st.session_state:
  st.session_state.mensagens = []
if "usuario_ativo_id" not in st.session_state:
  st.session_state.usuario_ativo_id = None
if "ultimo_agente" not in st.session_state:
  st.session_state.ultimo_agente = "Aguardando pergunta..."
if "ultima_metrica" not in st.session_state:
  st.session_state.ultima_metrica = {
      "latencia": 0.0,
      "tokens_prompt": 0,
      "tokens_resposta": 0,
      "tokens_total": 0,
  }

with st.sidebar:
  st.header("👤 Seleção de Usuário")
  usuarios = listar_usuarios()
  opcoes = {
      f"{'🧪 [Demo] ' if u['is_demo'] else '👤 '}{u['nome']}": u["id"]
      for u in usuarios
  }
  opcoes["➕ Cadastrar Novo Usuário"] = -1

  escolha_label = st.selectbox("Perfil ativo:", list(opcoes.keys()))
  escolha_id = opcoes[escolha_label]

  if escolha_id == -1:
    with st.form("form_novo_usuario"):
      novo_nome = st.text_input("Nome *", placeholder="Ex: Everson")
      nova_renda = st.number_input(
          "Renda líquida mensal (R$)", min_value=0.0, step=100.0
      )
      novo_obj = st.text_input(
          "Objetivo principal", placeholder="Ex: Montar reserva de emergência"
      )
      if st.form_submit_button("Criar Perfil", use_container_width=True):
        if novo_nome.strip():
          novo_id = criar_usuario(novo_nome, nova_renda, novo_obj)
          st.session_state.usuario_ativo_id = novo_id
          st.session_state.mensagens = []
          st.success(f"Usuário {novo_nome} criado no PostgreSQL!")
          st.rerun()
        else:
          st.warning("Informe um nome para criar o perfil.")
    st.stop()

  if st.session_state.usuario_ativo_id != escolha_id:
    st.session_state.usuario_ativo_id = escolha_id
    st.session_state.mensagens = []
    st.rerun()

  st.divider()
  st.header("📄 Indexar Comprovantes (RAG)")
  arquivo_enviado = st.file_uploader(
      "Upload de PDF ou Imagem", type=["pdf", "png", "jpg", "jpeg"]
  )
  if arquivo_enviado is not None:
    chave_arquivo = f"{escolha_id}_{arquivo_enviado.name}_{arquivo_enviado.size}"
    if st.session_state.get("ultimo_arquivo_indexado") != chave_arquivo:
      with st.spinner("Extraindo texto e gerando vetores no pgvector..."):
        texto_doc = extrair_texto_arquivo(arquivo_enviado)
        if texto_doc.strip():
          indexar_documento_usuario(escolha_id, arquivo_enviado.name, texto_doc)
          st.session_state.ultimo_arquivo_indexado = chave_arquivo
          st.success("Documento vetorizado e salvo no PostgreSQL!")

  st.divider()
  st.header("📈 Base de Mercado (BCB / Open Finance)")
  if st.button("🔄 Atualizar Taxas Agora", use_container_width=True):
    with st.spinner("Atualizando BCB, Tesouro e Open Finance..."):
      res = gerar_base_completa(forcar=True)
      st.success(f"Base atualizada ({res.get('total_geral', 0)} ofertas)!")

  st.divider()
  st.header("📊 Observabilidade Local")
  st.info(f"**Rota Ativa:** {st.session_state.ultimo_agente}")
  m = st.session_state.ultima_metrica
  col1, col2 = st.columns(2)
  col1.metric("Latência", f"{m['latencia']:.2f} s")
  col2.metric("Tokens Totais", f"{m['tokens_total']}")
  st.caption(f"Prompt: {m['tokens_prompt']} | Resposta: {m['tokens_resposta']}")

for m in st.session_state.mensagens:
  st.chat_message(m["role"]).write(m["content"])

if pergunta := st.chat_input(
    "Pergunte sobre gastos, lance valores ou tire dúvidas sobre investimentos..."
):
  mensagens_antes = list(st.session_state.mensagens)
  st.session_state.mensagens.append({"role": "user", "content": pergunta})
  st.chat_message("user").write(pergunta)

  with st.spinner("Roteando e consultando PostgreSQL + pgvector..."):
    itens_salvos = extrair_e_persistir_lancamentos(escolha_id, pergunta)
    resposta, metricas, agente_usado = responder_com_roteamento(
        escolha_id, pergunta, mensagens_antes
    )

  if itens_salvos:
    st.toast("Salvo no banco: " + " | ".join(itens_salvos), icon="✅")

  st.session_state.ultimo_agente = agente_usado
  st.session_state.ultima_metrica = metricas
  st.session_state.mensagens.append({"role": "assistant", "content": resposta})
  st.rerun()