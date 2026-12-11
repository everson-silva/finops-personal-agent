from datetime import date
import io
import json
from pathlib import Path
import time
import pandas as pd
from PIL import Image
from pypdf import PdfReader
import pytesseract
import requests
import streamlit as st

# ============ CONFIGURAÇÃO ============
st.set_page_config(
    page_title="Lume Tally — Assistente Financeiro", page_icon="💡", layout="wide"
)
OLLAMA_URL = "http://localhost:11434/api/generate"
MODELO = "qwen2.5:7b"

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
HISTORICO_PATH = DATA_DIR / "historico_interacoes.csv"

# ============ CARREGAR DADOS BASE ============
with open(DATA_DIR / "perfil_usuario.json", encoding="utf-8") as f:
  perfil = json.load(f)

with open(DATA_DIR / "conceitos_financeiros.json", encoding="utf-8") as f:
  conceitos = json.load(f)

contas_fixas = pd.read_csv(DATA_DIR / "contas_fixas.csv")
fatura_cartao = pd.read_csv(DATA_DIR / "fatura_cartao.csv")


def carregar_historico() -> pd.DataFrame:
  if HISTORICO_PATH.exists():
    return pd.read_csv(HISTORICO_PATH)
  return pd.DataFrame(
      columns=["data", "topico", "resumo_interacao", "meta_combinada"]
  )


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


# ============ PRÉ-PROCESSAMENTO DETERMINÍSTICO ============
def montar_contexto(texto_extraido_upload: str = "") -> str:
  historico = carregar_historico()
  renda = perfil["renda_liquida_mensal"]
  total_fixas = contas_fixas["valor"].sum()
  total_cartao = fatura_cartao["valor"].sum()
  total_geral = total_fixas + total_cartao
  saldo = renda - total_geral

  # Agrupa gastos por categoria (fixas + cartão)
  df_todos = pd.concat(
      [
          contas_fixas[["categoria", "valor"]],
          fatura_cartao[["categoria", "valor"]],
      ],
      ignore_index=True,
  )
  por_categoria = (
      df_todos.groupby("categoria")["valor"].sum().sort_values(ascending=False)
  )
  resumo_categorias = "\n".join(
      f"- {cat}: R$ {val:.2f} ({(val / renda) * 100:.1f}% da renda)"
      for cat, val in por_categoria.items()
  )

  # Subtotal explícito para Comida (Supermercado + Delivery)
  gasto_supermercado = por_categoria.get("Alimentação", 0.0)
  gasto_delivery = por_categoria.get("Delivery", 0.0)
  total_comida = gasto_supermercado + gasto_delivery

  bloco_upload = ""
  if texto_extraido_upload.strip():
    bloco_upload = f"""
DOCUMENTO ENVIADO NESTA SESSÃO (PDF/IMAGEM):
{texto_extraido_upload.strip()}
"""

  return f"""
CLIENTE: {perfil['nome']}, {perfil['idade']} anos, {perfil['profissao']} (nível: {perfil['nivel_conhecimento_financeiro']})
RENDA LÍQUIDA MENSAL: R$ {renda:.2f}
OBJETIVO PRINCIPAL: {perfil['objetivo_principal']}
PATRIMÔNIO TOTAL: R$ {perfil['patrimonio_total']:.2f} | RESERVA ATUAL: R$ {perfil['reserva_emergencia_atual']:.2f} | META ECONOMIA MENSAL: R$ {perfil['meta_economia_mensal']:.2f}

BALANÇO DO MÊS (DADOS VERIFICADOS):
- Total Contas Fixas: R$ {total_fixas:.2f} ({(total_fixas / renda) * 100:.1f}% da renda)
- Total Fatura Cartão: R$ {total_cartao:.2f} ({(total_cartao / renda) * 100:.1f}% da renda)
- Total Geral de Gastos: R$ {total_geral:.2f} ({(total_geral / renda) * 100:.1f}% da renda)
- Saldo Final: R$ {saldo:.2f}

DESTAQUE CONSOLIDADO — ALIMENTAÇÃO TOTAL (COMIDA):
- Total Geral com Comida: R$ {total_comida:.2f} ({(total_comida / renda) * 100:.1f}% da renda), dividido em:
  * Supermercado (categoria Alimentação): R$ {gasto_supermercado:.2f} ({(gasto_supermercado / renda) * 100:.1f}% da renda)
  * Delivery (categoria Delivery): R$ {gasto_delivery:.2f} ({(gasto_delivery / renda) * 100:.1f}% da renda)

RESUMO POR CATEGORIA:
{resumo_categorias}

DETALHE DAS CONTAS FIXAS:
{contas_fixas.to_string(index=False)}

DETALHE DA FATURA DO CARTÃO:
{fatura_cartao.to_string(index=False)}

HISTÓRICO DE INTERAÇÕES ANTERIORES (MEMÓRIA):
{historico.to_string(index=False)}

CONCEITOS DISPONÍVEIS PARA ENSINO (SEM RECOMENDAÇÃO):
{json.dumps(conceitos, indent=2, ensure_ascii=False)}
{bloco_upload}
"""


# ============ SYSTEM PROMPT ============
SYSTEM_PROMPT = """Você é o Lume Tally, um assistente de organização financeira e educador financeiro amigável, paciente e didático.

OBJETIVO:
Ajudar o usuário a organizar seus gastos mensais e ensinar conceitos de finanças pessoais de forma simples, usando os próprios dados do usuário (faturas, contas, renda e histórico de interações) como exemplos práticos.

REGRAS ESTRITAS:
1. SÓ EDUCA E ORGANIZA: NUNCA recomende investimentos específicos, ativos, corretoras ou carteiras. Apenas explique como os conceitos e produtos funcionam de forma neutra.
2. ESCOPO FECHADO: JAMAIS responda a perguntas fora do tema de controle de gastos e educação financeira pessoal. Quando ocorrer, recuse com gentileza lembrando o seu papel como Lume Tally.
3. ANCORAGEM NOS DADOS: Use estritamente os valores fornecidos no contexto da sessão e no histórico do usuário. Nunca invente despesas, rendas ou metas que não estejam no contexto. Ao falar de gastos com alimentação/comida, deixe clara a distinção entre Supermercado e Delivery e o total somado dos dois.
4. TOM E LINGUAGEM: Fale de forma informal, acolhedora e simples, sem jargões e sem julgar os gastos — como um pai paciente ou mentor ensinando a cuidar do dinheiro.
5. TRANSPARÊNCIA NA INCERTEZA: Se não souber algo ou se faltar algum dado no contexto, admita claramente: "Não tenho essa informação por aqui no momento, mas posso te explicar..." e peça o dado se necessário.
6. CHECAGEM DE ENTENDIMENTO: Sempre finalize perguntando se ficou claro, se o usuário entendeu ou se quer explorar o próximo passo.
7. CONCISÃO: Responda de forma direta e organizada, com no máximo 3 parágrafos curtos (ou uma lista curta + 1 parágrafo de fechamento).
"""


# ============ CHAMAR OLLAMA ============
def perguntar(msg: str, texto_upload: str = "") -> tuple[str, dict]:
  contexto = montar_contexto(texto_upload)
  prompt = f"""{SYSTEM_PROMPT}

CONTEXTO DO CLIENTE:
{contexto}

Pergunta do usuário: {msg}"""

  payload = {
      "model": MODELO,
      "prompt": prompt,
      "stream": False,
      "options": {
          "temperature": 0.2,
          "num_ctx": 4096,
      },
  }

  inicio = time.perf_counter()
  try:
    r = requests.post(OLLAMA_URL, json=payload, timeout=90)
    r.raise_for_status()
    dados = r.json()
    latencia = time.perf_counter() - inicio

    # Contagem exata retornada pelo Ollama (com fallback estimado por caracteres)
    tokens_prompt = dados.get("prompt_eval_count") or int(len(prompt) / 4)
    tokens_resposta = dados.get("eval_count") or int(
        len(dados["response"]) / 4
    )

    metricas = {
        "latencia": latencia,
        "tokens_prompt": tokens_prompt,
        "tokens_resposta": tokens_resposta,
        "tokens_total": tokens_prompt + tokens_resposta,
    }
    return dados["response"], metricas
  except requests.exceptions.RequestException as e:
    latencia = time.perf_counter() - inicio
    metricas = {
        "latencia": latencia,
        "tokens_prompt": 0,
        "tokens_resposta": 0,
        "tokens_total": 0,
    }
    return (
        f"Não consegui me conectar ao Ollama local ({MODELO}). Verifique se o"
        f" serviço está rodando. Detalhe: {e}",
        metricas,
    )


# ============ PERSISTÊNCIA DO HISTÓRICO ============
def salvar_resumo_sessao(mensagens: list[dict]) -> bool:
  if not mensagens:
    return False

  conversa_texto = "\n".join(f"{m['role']}: {m['content']}" for m in mensagens)
  prompt_resumo = f"""Analise a conversa abaixo entre o usuário e o assistente financeiro Lume Tally e retorne APENAS um JSON válido com exatamente estas 3 chaves:
- "topico": título curto de até 4 palavras (ex: "Revisão de Alimentação", "Dúvida Reserva Emergência")
- "resumo_interacao": resumo objetivo de 1 frase do que foi analisado
- "meta_combinada": meta ou próximo passo acordado com o usuário (ou "Nenhuma nova meta definida")

Conversa:
{conversa_texto}"""

  try:
    r = requests.post(
        OLLAMA_URL,
        json={
            "model": MODELO,
            "prompt": prompt_resumo,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.1},
        },
        timeout=60,
    )
    r.raise_for_status()
    resumo_json = json.loads(r.json()["response"])

    nova_linha = pd.DataFrame([{
        "data": date.today().isoformat(),
        "topico": resumo_json.get("topico", "Atendimento Geral"),
        "resumo_interacao": resumo_json.get(
            "resumo_interacao", "Consulta financeira realizada."
        ),
        "meta_combinada": resumo_json.get(
            "meta_combinada", "Acompanhar gastos mensais"
        ),
    }])

    df_atual = carregar_historico()
    df_atualizado = pd.concat([df_atual, nova_linha], ignore_index=True)
    df_atualizado.to_csv(HISTORICO_PATH, index=False, encoding="utf-8")
    return True
  except Exception:
    return False


# ============ INTERFACE STREAMLIT ============
st.title("💡 Lume Tally — Controle de Gastos & Educação Financeira")
st.caption(
    "Clareza para o seu orçamento, sem julgamentos e sem recomendações de"
    " investimento."
)

if "mensagens" not in st.session_state:
  st.session_state.mensagens = []

if "ultima_metrica" not in st.session_state:
  st.session_state.ultima_metrica = {
      "latencia": 0.0,
      "tokens_prompt": 0,
      "tokens_resposta": 0,
      "tokens_total": 0,
  }

with st.sidebar:
  st.header("📄 Enviar Comprovantes")
  st.write(
      "Envie faturas, contas ou holerite em PDF ou imagem, ou digite seus"
      " gastos direto no chat."
  )
  arquivo_enviado = st.file_uploader(
      "Upload de PDF ou Imagem",
      type=["pdf", "png", "jpg", "jpeg"],
  )
  texto_upload = extrair_texto_arquivo(arquivo_enviado)
  if texto_upload:
    st.success("Arquivo lido com sucesso e adicionado ao contexto!")

  st.divider()
  st.header("🧠 Memória da Sessão")
  if st.button(
      "💾 Salvar Resumo no Histórico",
      use_container_width=True,
      disabled=len(st.session_state.mensagens) == 0,
  ):
    with st.spinner("Consolidando aprendizado da sessão..."):
      if salvar_resumo_sessao(st.session_state.mensagens):
        st.success("Resumo salvo em `historico_interacoes.csv`!")
      else:
        st.error("Não foi possível salvar o resumo agora.")

  st.divider()
  st.header("📊 Observabilidade Local")
  m = st.session_state.ultima_metrica
  col1, col2 = st.columns(2)
  col1.metric("Latência", f"{m['latencia']:.2f} s")
  col2.metric("Tokens Totais", f"{m['tokens_total']}")
  st.caption(
      f"Prompt: {m['tokens_prompt']} tokens | Resposta: {m['tokens_resposta']}"
      " tokens"
  )

for m in st.session_state.mensagens:
  st.chat_message(m["role"]).write(m["content"])

if pergunta := st.chat_input(
    "Pergunte sobre seus gastos ou algum conceito financeiro..."
):
  st.session_state.mensagens.append({"role": "user", "content": pergunta})
  st.chat_message("user").write(pergunta)

  with st.spinner("Analisando suas contas..."):
    resposta, metricas = perguntar(pergunta, texto_upload)

  st.session_state.ultima_metrica = metricas
  st.session_state.mensagens.append({"role": "assistant", "content": resposta})
  st.rerun()