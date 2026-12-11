import json
import time
import requests
from config import LLM_MODEL, OLLAMA_GENERATE_URL
from .budget_agent import agente_gestor_orcamento
from .investment_agent import agente_educador_investimentos


def classificar_intencao(pergunta: str, historico_chat: str = "") -> str:
  """Roteador híbrido (regras determinísticas de alta precisão + LLM contextual)."""
  p_low = pergunta.lower()

  # 1. Regras determinísticas para perguntas claras de investimento/aplicação/taxas
  termos_invest = [
      "aplicar",
      "investir",
      "investimento",
      "investimentos",
      "onde colocar",
      "onde guardar",
      "render",
      "rendimento",
      "selic",
      "cdi",
      "ipca",
      "tesouro",
      "cdb",
      "rdb",
      "lci",
      "lca",
      "cri",
      "cra",
      "debênture",
      "debenture",
      "liquidez",
      "reserva de emergência",
      "reserva de emergencia",
      "open finance",
      "taxa",
      "taxas",
      "juros",
      "poupanca",
      "poupança",
  ]
  if any(t in p_low for t in termos_invest):
    return "INVESTIMENTOS"

  # 2. Classificação contextual via LLM para casos abertos ou ambíguos
  prompt_roteador = f"""Classifique a intenção da pergunta atual do usuário em APENAS UMA destas 3 rotas:
- "ORCAMENTO": gastos, despesas, saldo, faturas, renda, economia mensal, detalhamento de extrato ou lançamento de valores.
- "INVESTIMENTOS": dúvidas sobre investimentos, onde aplicar dinheiro, indexadores (Selic, CDI, IPCA), títulos (Tesouro Direto, CDB, RDB, LCI, LCA, CRI, CRA, Debêntures), liquidez, imposto de renda em aplicações, reserva de emergência ou continuação de perguntas anteriores sobre mercado financeiro.
- "FORA_ESCOPO": assuntos totalmente sem relação com dinheiro, economia, orçamento ou finanças (ex: clima, futebol, receitas culinárias, programação).

Contexto recente da conversa (use apenas se a pergunta atual for uma continuação curta):
{historico_chat[-600:]}

Retorne APENAS JSON válido: {{"rota": "ORCAMENTO" | "INVESTIMENTOS" | "FORA_ESCOPO"}}
Pergunta atual: "{pergunta}" """

  try:
    r = requests.post(
        OLLAMA_GENERATE_URL,
        json={
            "model": LLM_MODEL,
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


def responder_com_roteamento(
    usuario_id: int, pergunta: str, mensagens_anteriores: list[dict]
) -> tuple[str, dict, str]:
  historico_chat = (
      "\n".join(
          f"{'Usuário' if m['role'] == 'user' else 'Lume Tally'}: {m['content']}"
          for m in mensagens_anteriores[-4:]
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
