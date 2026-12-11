import streamlit as st
from agents import (
    extrair_e_persistir_lancamentos,
    responder_com_roteamento,
    salvar_resumo_sessao,
)
from config import LLM_MODEL
from db import (
    criar_usuario,
    indexar_documento_usuario,
    inicializar_seed,
    listar_usuarios,
)
from pipelines import extrair_texto_arquivo, sincronizar_base_mercado

st.set_page_config(
    page_title="Lume Tally — Assistente Financeiro", page_icon="💡", layout="wide"
)

if "db_inicializado" not in st.session_state:
  try:
    inicializar_seed()
    sincronizar_base_mercado(forcar=False)
    st.session_state.db_inicializado = True
  except Exception as e:
    st.error(
        "Não foi possível conectar ao PostgreSQL. Verifique se o Docker"
        f" (`docker compose up -d`) está rodando. Detalhe: {e}"
    )
    st.stop()

st.title("💡 Lume Tally — Controle de Gastos & Educação Financeira")
st.caption(
    "Arquitetura Multi-Agente Local-First com PostgreSQL + pgvector, BCB, Open"
    f" Finance & Ollama ({LLM_MODEL})"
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
      res = sincronizar_base_mercado(forcar=True)
      st.success(f"Base atualizada ({res.get('total_geral', 0)} ofertas)!")

  st.divider()
  st.header("🧠 Memória da Sessão")
  if st.button(
      "💾 Salvar Resumo no Banco",
      use_container_width=True,
      disabled=len(st.session_state.mensagens) == 0,
  ):
    with st.spinner("Consolidando aprendizado no PostgreSQL..."):
      if salvar_resumo_sessao(escolha_id, st.session_state.mensagens):
        st.success("Resumo persistido na tabela `historico_interacoes`!")
      else:
        st.error("Erro ao salvar resumo.")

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
