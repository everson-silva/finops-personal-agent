import json
import pandas as pd
import requests
from config import LLM_MODEL, OLLAMA_GENERATE_URL
from db import (
    atualizar_renda_usuario,
    inserir_transacao,
    obter_dados_completos_usuario,
    salvar_historico_db,
)
from .llm_client import executar_llm


def extrair_e_persistir_lancamentos(
    usuario_id: int, mensagem_usuario: str
) -> list[str]:
  """Extrai receitas ou despesas declaradas na mensagem do usuário e grava no PostgreSQL."""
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
        OLLAMA_GENERATE_URL,
        json={
            "model": LLM_MODEL,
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

  return executar_llm(prompt)


def salvar_resumo_sessao(usuario_id: int, mensagens: list[dict]) -> bool:
  if not mensagens:
    return False
  conversa_texto = "\n".join(f"{m['role']}: {m['content']}" for m in mensagens)
  prompt_resumo = f"""Analise a conversa abaixo e retorne APENAS um JSON válido com estas 3 chaves:
- "topico": título curto de até 4 palavras
- "resumo_interacao": resumo objetivo de 1 frase
- "meta_combinada": meta acordada (ou "Nenhuma nova meta definida")

Conversa:
{conversa_texto}"""

  try:
    r = requests.post(
        OLLAMA_GENERATE_URL,
        json={
            "model": LLM_MODEL,
            "prompt": prompt_resumo,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.1},
        },
        timeout=60,
    )
    r.raise_for_status()
    res = json.loads(r.json()["response"])
    salvar_historico_db(
        usuario_id,
        res.get("topico", "Atendimento"),
        res.get("resumo_interacao", "Sessão financeira realizada."),
        res.get("meta_combinada", "Acompanhar gastos"),
    )
    return True
  except Exception:
    return False
