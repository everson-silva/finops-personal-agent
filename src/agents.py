import json
import time
import pandas as pd
import requests
from database import (
    buscar_contexto_vetorial,
    get_conn,
    obter_dados_completos_usuario,
)

OLLAMA_URL = "http://localhost:11434/api/generate"
MODELO = "qwen2.5:7b"


def obter_indexadores_atuais() -> dict:
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute("""
          SELECT data_coleta, selic_meta_aa, cdi_anualizado_aa, ipca_mensal
          FROM indexadores_mercado
          ORDER BY id DESC LIMIT 1;
      """)
      row = cur.fetchone()
      if row:
        return {
            "data_coleta": row[0].strftime("%d/%m/%Y %H:%M"),
            "selic": float(row[1]),
            "cdi": float(row[2]),
            "ipca": float(row[3]),
        }
  return {"data_coleta": "Não coletado", "selic": 0.0, "cdi": 0.0, "ipca": 0.0}


def classificar_intencao(pergunta: str, historico_chat: str = "") -> str:
  """Roteador contextual que considera a conversa recente para não bloquear perguntas curtas de continuação."""
  prompt_roteador = f"""Classifique a intenção da pergunta atual do usuário em APENAS UMA destas 3 rotas:
- "ORCAMENTO": gastos, despesas, saldo, faturas, renda, economia mensal, metas de corte ou lançamento de valores.
- "INVESTIMENTOS": dúvidas sobre investimentos, economia, indexadores (Selic, CDI, IPCA), títulos (Tesouro Direto, CDB, RDB, LCI, LCA, CRI, CRA, Debêntures), liquidez, imposto de renda em aplicações, reserva de emergência ou continuação de perguntas anteriores sobre mercado financeiro.
- "FORA_ESCOPO": assuntos totalmente sem relação com dinheiro, economia, orçamento ou finanças (ex: clima, futebol, receitas culinárias, programação).

Contexto recente da conversa:
{historico_chat}

Retorne APENAS JSON válido: {{"rota": "ORCAMENTO" | "INVESTIMENTOS" | "FORA_ESCOPO"}}
Pergunta atual: "{pergunta}" """

  try:
    r = requests.post(
        OLLAMA_URL,
        json={
            "model": MODELO,
            "prompt": prompt_roteador,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.0, "num_predict": 30},
        },
        timeout=20,
    )
    return json.loads(r.json()["response"]).get("rota", "INVESTIMENTOS")
  except Exception:
    return "INVESTIMENTOS"


def _executar_llm(prompt: str) -> tuple[str, dict]:
  inicio = time.perf_counter()
  try:
    r = requests.post(
        OLLAMA_URL,
        json={
            "model": MODELO,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.15, "num_ctx": 4096},
        },
        timeout=90,
    )
    r.raise_for_status()
    dados = r.json()
    latencia = time.perf_counter() - inicio
    tokens_prompt = dados.get("prompt_eval_count") or int(len(prompt) / 4)
    tokens_resposta = dados.get("eval_count") or int(
        len(dados["response"]) / 4
    )
    return dados["response"], {
        "latencia": latencia,
        "tokens_prompt": tokens_prompt,
        "tokens_resposta": tokens_resposta,
        "tokens_total": tokens_prompt + tokens_resposta,
    }
  except requests.exceptions.RequestException as e:
    return (
        f"Erro ao conectar no Ollama ({MODELO}): {e}",
        {
            "latencia": 0.0,
            "tokens_prompt": 0,
            "tokens_resposta": 0,
            "tokens_total": 0,
        },
    )


def agente_educador_investimentos(
    usuario_id: int, pergunta: str, historico_chat: str
) -> tuple[str, dict]:
  """Especialista em educação sobre investimentos com glossário ancorado para evitar alucinação de siglas."""
  dados_usuario = obter_dados_completos_usuario(usuario_id)
  perfil = dados_usuario["perfil"]
  indexadores = obter_indexadores_atuais()
  trechos_mercado_rag = buscar_contexto_vetorial(usuario_id, pergunta, limite=6)

  system_investimentos = """Você é o Especialista em Educação sobre Investimentos do Lume Tally.

OBJETIVO:
Ensinar conceitos de investimentos e explicar como funcionam produtos financeiros das 3 classes disponíveis na base, usando os indexadores oficiais do Banco Central e exemplos reais do Open Finance como ilustração didática.

GLOSSÁRIO OBRIGATÓRIO (NUNCA INVENTE OUTRO SIGNIFICADO PARA ESTAS SIGLAS):
- Indexador: índice econômico usado como referência para corrigir o rendimento de uma aplicação (ex: Selic, CDI ou IPCA).
- Selic: taxa básica de juros da economia brasileira definida pelo Banco Central.
- CDI: Certificado de Depósito Interbancário (taxa de referência dos bancos, muito próxima da Selic).
- IPCA: Índice Nacional de Preços ao Consumidor Amplo (mede a inflação oficial do país).
- CDB / RDB: Certificado / Recibo de Depósito Bancário (títulos emitidos por bancos, com incidência de IR regressivo).
- LCI / LCA: Letra de Crédito Imobiliário / Letra de Crédito do Agronegócio (emitidas por bancos e isentas de IR para Pessoa Física).
- CRI / CRA: Certificado de Recebíveis Imobiliários / do Agronegócio (crédito privado emitido por securitizadoras, isentos de IR para PF, sem garantia do FGC).
- Debêntures: títulos de dívida emitidos por empresas privadas para financiar seus projetos.

REGRAS ESTRITAS:
1. NUNCA RECOMENDE: Jamais diga qual banco, corretora, empresa emissora ou título específico o usuário deve comprar, nem monte carteiras. Se o usuário perguntar "qual rende mais?" ou "onde devo investir?", compare as características (risco, liquidez, isenção de IR e indexador) de 2 ou 3 exemplos da base sem indicar escolha.
2. DADOS E MATEMÁTICA EXATA: Use estritamente os valores de Selic, CDI, IPCA e as ofertas reais recuperadas no contexto. Compare os números corretamente (ex: 13,75% é maior que 13,65%).
3. PERSONALIZAÇÃO DIDÁTICA: Use a renda e a reserva atual do usuário apenas como exemplo ilustrativo quando fizer sentido.
4. TOM E ESTRUTURA: Linguagem simples, acolhedora, sem jargões difíceis, no máximo 3 parágrafos curtos, sempre encerrando com uma pergunta para checar se o usuário entendeu."""

  prompt = f"""{system_investimentos}

PERFIL DO ALUNO (PARA EXEMPLOS NUMÉRICOS):
- Nome: {perfil['nome']}
- Renda líquida mensal: R$ {perfil['renda_liquida_mensal']:.2f}
- Reserva de emergência atual: R$ {perfil['reserva_emergencia_atual']:.2f}
- Objetivo: {perfil['objetivo_principal']}

INDICADORES OFICIAIS DO MERCADO (BCB - Coletado em {indexadores['data_coleta']}):
- Taxa Selic Meta: {indexadores['selic']}% a.a.
- CDI Anualizado: {indexadores['cdi']}% a.a.
- IPCA (último mês): {indexadores['ipca']}%

EXEMPLOS DE TÍTULOS E CONCEITOS RECUPERADOS (PGVECTOR RAG - TESOURO DIRETO, BANCOS & CRÉDITO PRIVADO):
{trechos_mercado_rag}

HISTÓRICO RECENTE DA CONVERSA:
{historico_chat}

Pergunta do usuário: {pergunta}"""

  return _executar_llm(prompt)


def agente_gestor_orcamento(
    usuario_id: int, pergunta: str, historico_chat: str
) -> tuple[str, dict]:
  """Especialista focado em fluxo de caixa, despesas, Supermercado vs Delivery e metas."""
  dados = obter_dados_completos_usuario(usuario_id)
  perfil = dados["perfil"]
  df_t = dados["transacoes"]
  df_h = dados["historico"]

  renda = perfil["renda_liquida_mensal"]
  despesas = (
      df_t[df_t["tipo"] == "despesa"] if not df_t.empty else pd.DataFrame()
  )

  system_orcamento = """Você é o Especialista em Controle de Orçamento do Lume Tally.
Ajude o usuário a organizar seus gastos e acompanhar suas metas com tom acolhedor, sem julgamentos, usando apenas os números verificados do banco de dados.
Ao falar de comida/alimentação, sempre diferencie Supermercado (Alimentação) de Delivery e mostre o total somado.
Máximo de 3 parágrafos curtos e finalize perguntando se ficou claro."""

  if despesas.empty and renda == 0:
    contexto_sql = (
        f"CLIENTE: {perfil['nome']} (Sem renda e sem despesas lançadas ainda)."
        " Oriente-o a digitar sua renda e gastos no chat ou subir um PDF/imagem"
        " no botão Upload."
    )
  else:
    total_despesas = despesas["valor"].sum() if not despesas.empty else 0.0
    saldo = renda - total_despesas
    if not despesas.empty:
      por_cat = (
          despesas.groupby("categoria")["valor"]
          .sum()
          .sort_values(ascending=False)
      )
      resumo_cat = "\n".join(f"- {c}: R$ {v:.2f}" for c, v in por_cat.items())
      comida_total = por_cat.get("Alimentação", 0.0) + por_cat.get(
          "Delivery", 0.0
      )
    else:
      resumo_cat = "Nenhuma despesa lançada."
      comida_total = 0.0

    contexto_sql = f"""CLIENTE: {perfil['nome']} | Renda: R$ {renda:.2f} | Total Despesas: R$ {total_despesas:.2f} | Saldo: R$ {saldo:.2f}
Total Comida (Supermercado + Delivery): R$ {comida_total:.2f}
Resumo por Categoria:\n{resumo_cat}
Lançamentos:\n{df_t.to_string(index=False) if not df_t.empty else 'Nenhum'}
Histórico de Metas:\n{df_h.to_string(index=False) if not df_h.empty else 'Nenhum'}"""

  prompt = f"""{system_orcamento}

DADOS DO BANCO (POSTGRESQL):
{contexto_sql}

HISTÓRICO RECENTE DA CONVERSA:
{historico_chat}

Pergunta do usuário: {pergunta}"""

  return _executar_llm(prompt)


def responder_com_roteamento(
    usuario_id: int, pergunta: str, mensagens_anteriores: list[dict]
) -> tuple[str, dict, str]:
  historico_chat = (
      "\n".join(
          f"{'Usuário' if m['role'] == 'user' else 'Lume Tally'}: {m['content']}"
          for m in mensagens_anteriores[-6:]
      )
      or "Início da conversa."
  )

  inicio_rota = time.perf_counter()
  rota = classificar_intencao(pergunta, historico_chat)
  tempo_rota = time.perf_counter() - inicio_rota

  if rota == "FORA_ESCOPO":
    return (
        "Sou o Lume Tally, seu assistente de controle de gastos e educação"
        " financeira, então não consigo responder sobre temas fora de finanças"
        " pessoais. Posso te ajudar a revisar seu orçamento ou explicar como"
        " funciona algum investimento?",
        {
            "latencia": tempo_rota,
            "tokens_prompt": 0,
            "tokens_resposta": 0,
            "tokens_total": 0,
        },
        "🛡️ Guardrail (Fora de Escopo)",
    )

  if rota == "INVESTIMENTOS":
    resp, metricas = agente_educador_investimentos(
        usuario_id, pergunta, historico_chat
    )
    metricas["latencia"] += tempo_rota
    return resp, metricas, "📈 Educador de Investimentos (BCB + Open Finance)"

  resp, metricas = agente_gestor_orcamento(usuario_id, pergunta, historico_chat)
  metricas["latencia"] += tempo_rota
  return resp, metricas, "💰 Gestor de Orçamento (PostgreSQL)"