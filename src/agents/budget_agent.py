import json
import logging
import re
import pandas as pd
import requests
from config import LLM_MODEL, OLLAMA_GENERATE_URL
from db import (
    atualizar_renda_usuario,
    buscar_contexto_vetorial,
    inserir_transacao,
    obter_dados_completos_usuario,
    salvar_historico_db,
)
from .llm_client import executar_llm

logger = logging.getLogger(__name__)


def _parse_json_resiliente(texto_bruto: str) -> dict:
  """Extrai e faz parse de JSON mesmo se o modelo envolver em ```json ou texto extra."""
  limpo = texto_bruto.strip()
  limpo = re.sub(r"^```(?:json)?\s*", "", limpo, flags=re.IGNORECASE)
  limpo = re.sub(r"\s*```$", "", limpo)
  try:
    return json.loads(limpo)
  except json.JSONDecodeError:
    match = re.search(r"\{.*\}", limpo, flags=re.DOTALL)
    if match:
      return json.loads(match.group(0))
    raise


def _normalizar_valor_brl(valor_raw) -> float:
  """Converte string ou número monetário BRL (ex: 'R$ 1.234,56' ou 1234.56) em float."""
  if isinstance(valor_raw, (int, float)):
    return float(valor_raw)
  s = str(valor_raw or "0").replace("R$", "").replace(" ", "").strip()
  if not s:
    return 0.0
  if "," in s and "." in s:
    s = s.replace(".", "").replace(",", ".")
  elif "," in s:
    s = s.replace(",", ".")
  try:
    return float(s)
  except ValueError:
    return 0.0


def _inferir_categoria_por_texto(descricao: str, categoria_llm: str) -> str:
  """Garante classificação determinística para itens de mercado, delivery e contas fixas."""
  desc_low = descricao.lower()
  if any(
      k in desc_low
      for k in [
          "supermercado",
          "mercado",
          "hortifrúti",
          "hortifruti",
          "açougue",
          "acougue",
          "padaria",
          "feira",
          "atacad",
      ]
  ):
    return "Alimentação"
  if any(
      k in desc_low
      for k in [
          "delivery",
          "ifood",
          "rappi",
          "hamburgueria",
          "pizzaria",
          "japonesa",
          "lanche",
      ]
  ):
    return "Delivery"
  if any(k in desc_low for k in ["aluguel", "condomínio", "condominio", "iptu"]):
    return "Moradia"
  if any(
      k in desc_low
      for k in [
          "energia",
          "luz",
          "água",
          "agua",
          "internet",
          "telefone",
          "financiamento",
          "parcela",
      ]
  ):
    return "Contas Fixas"
  if any(
      k in desc_low
      for k in ["posto", "gasolina", "etanol", "combustível", "combustivel", "uber", "99"]
  ):
    return "Transporte"
  if any(
      k in desc_low
      for k in ["drogaria", "farmácia", "farmacia", "medicamento", "consulta"]
  ):
    return "Saúde"
  if any(
      k in desc_low
      for k in ["restaurante", "choperia", "jantar", "streaming", "cinema"]
  ):
    return "Lazer"
  return categoria_llm or "Outros"


def _extrair_fallback_regex(nome_arquivo: str, texto_documento: str) -> dict:
  """Fallback determinístico via regex caso o LLM local não retorne itens no JSON."""
  texto_low = texto_documento.lower()
  # Verifica se é holerite
  if any(k in texto_low for k in ["holerite", "contracheque", "salário líquido", "salario liquido"]):
    m_liq = re.search(
        r"(?:sal[áa]rio\s+l[íi]quido|valor\s+l[íi]quido|total\s+l[íi]quido)[^\d]{0,30}(?:r\$\s*)?([\d\.]+,\d{2})",
        texto_low,
    )
    if m_liq:
      return {"renda": _normalizar_valor_brl(m_liq.group(1)), "transacoes": []}

  # Extrai linhas com data + descrição + valor BRL (ex: 05/12/2026 Supermercado Paulista R$ 684,50)
  transacoes = []
  padrao_linha = re.finditer(
      r"(?:(\d{2}/\d{2}(?:/\d{2,4})?)\s+)?([A-Za-zÀ-ÿ0-9\s\-\./&]{4,60}?)\s+R\$\s*([\d\.]+,\d{2})",
      texto_documento,
  )
  ignorar = {
      "total",
      "valor total",
      "pagamento mínimo",
      "pagamento minimo",
      "limite",
      "encargos",
      "subtotal",
      "saldo anterior",
      "salário bruto",
      "salario bruto",
      "descontos",
  }
  for m in padrao_linha:
    desc = " ".join(m.group(2).split()).strip(" -:")
    if not desc or any(ig in desc.lower() for ig in ignorar):
      continue
    val = _normalizar_valor_brl(m.group(3))
    if val > 0:
      cat = _inferir_categoria_por_texto(desc, "Outros")
      transacoes.append(
          {"tipo": "despesa", "categoria": cat, "descricao": desc, "valor": val}
      )

  # Se for um boleto único (aluguel, luz, financiamento) e achou só o valor do documento
  if not transacoes:
    m_doc = re.search(
        r"(?:valor\s+do\s+documento|total\s+a\s+pagar|valor\s+cobrado)[^\d]{0,30}R\$\s*([\d\.]+,\d{2})",
        texto_low,
    )
    if m_doc:
      val = _normalizar_valor_brl(m_doc.group(1))
      if val > 0:
        cat = _inferir_categoria_por_texto(nome_arquivo, "Contas Fixas")
        transacoes.append(
            {
                "tipo": "despesa",
                "categoria": cat,
                "descricao": nome_arquivo.replace(".pdf", ""),
                "valor": val,
            }
        )

  return {"renda": None, "transacoes": transacoes}


def extrair_e_persistir_documento(
    usuario_id: int, nome_arquivo: str, texto_documento: str
) -> list[str]:
  """Extrai renda líquida ou despesas estruturadas de PDFs/OCR enviados e grava no PostgreSQL."""
  if not texto_documento.strip():
    return []

  prompt_doc = f"""Você é um extrator financeiro. Leia o texto de "{nome_arquivo}" e extraia TODOS os lançamentos individuais com valor em reais.
- Se for holerite/contracheque: preencha "renda" com o Salário Líquido e deixe "transacoes" vazio [].
- Se for fatura, boleto ou conta: deixe "renda": null e liste cada item cobrado em "transacoes" (sem incluir o valor total somado da fatura para não duplicar).
- Use ponto decimal nos números (ex: 684.50).

Categorias: "Alimentação", "Delivery", "Moradia", "Transporte", "Lazer", "Saúde", "Educação", "Contas Fixas", "Outros".

Exemplo de resposta esperada:
{{
  "renda": null,
  "transacoes": [
    {{"tipo": "despesa", "categoria": "Alimentação", "descricao": "Supermercado Paulista", "valor": 684.50}},
    {{"tipo": "despesa", "categoria": "Delivery", "descricao": "Hamburgueria Artesanal", "valor": 89.90}}
  ]
}}

Texto do documento:
--- INICIO ---
{texto_documento[:4500]}
--- FIM ---
"""

  dados = {"renda": None, "transacoes": []}
  try:
    r = requests.post(
        OLLAMA_GENERATE_URL,
        json={
            "model": LLM_MODEL,
            "prompt": prompt_doc,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.0, "num_ctx": 4096},
        },
        timeout=120,
    )
    r.raise_for_status()
    dados = _parse_json_resiliente(r.json().get("response", "{}"))
  except Exception as e:
    logger.warning("LLM falhou na extração de %s, acionando fallback regex: %s", nome_arquivo, e)

  # Aciona fallback determinístico se o LLM devolveu vazio
  if not dados.get("renda") and not dados.get("transacoes"):
    dados = _extrair_fallback_regex(nome_arquivo, texto_documento)

  registrados = []
  if dados.get("renda") is not None:
    valor_renda = _normalizar_valor_brl(dados["renda"])
    if valor_renda > 0:
      atualizar_renda_usuario(usuario_id, valor_renda)
      registrados.append(f"Renda líquida atualizada: R$ {valor_renda:.2f}")

  for t in dados.get("transacoes", []):
    valor = _normalizar_valor_brl(t.get("valor", 0))
    if valor > 0:
      desc = str(t.get("descricao", nome_arquivo)).strip()
      cat = _inferir_categoria_por_texto(desc, t.get("categoria", "Outros"))
      inserir_transacao(
          usuario_id=usuario_id,
          origem="documento",
          tipo=t.get("tipo", "despesa"),
          categoria=cat,
          descricao=desc,
          valor=valor,
      )
      registrados.append(f"{cat}: {desc} (R$ {valor:.2f})")

  return registrados


def extrair_e_persistir_lancamentos(
    usuario_id: int, mensagem_usuario: str
) -> list[str]:
  """Extrai receitas ou despesas declaradas na mensagem do usuário e grava no PostgreSQL."""
  prompt_extracao = f"""Analise a mensagem do usuário abaixo e extraia APENAS valores financeiros reais que ele esteja declarando como renda recebida ou gasto realizado.
Se a mensagem for apenas uma pergunta ou dúvida (sem declarar valores novos), retorne {{"renda": null, "transacoes": []}}.

Categorias permitidas para despesas: "Alimentação" (supermercado, feira, hortifrúti, açougue, padaria), "Delivery", "Moradia", "Transporte", "Lazer", "Saúde", "Educação", "Contas Fixas", "Outros".

Retorne APENAS JSON válido no formato:
{{
  "renda": null,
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
        timeout=45,
    )
    r.raise_for_status()
    dados = _parse_json_resiliente(r.json().get("response", "{}"))
    registrados = []

    if dados.get("renda") is not None:
      valor_renda = _normalizar_valor_brl(dados["renda"])
      if valor_renda > 0:
        atualizar_renda_usuario(usuario_id, valor_renda)
        registrados.append(f"Renda atualizada: R$ {valor_renda:.2f}")

    for t in dados.get("transacoes", []):
      valor = _normalizar_valor_brl(t.get("valor", 0))
      if valor > 0:
        desc = str(t.get("descricao", "Lançamento via chat")).strip()
        cat = _inferir_categoria_por_texto(desc, t.get("categoria", "Outros"))
        inserir_transacao(
            usuario_id=usuario_id,
            origem="chat",
            tipo=t.get("tipo", "despesa"),
            categoria=cat,
            descricao=desc,
            valor=valor,
        )
        registrados.append(f"{cat}: {desc} (R$ {valor:.2f})")
    return registrados
  except Exception as e:
    logger.warning("Falha ao extrair lançamentos do chat: %s", e)
    return []


def agente_gestor_orcamento(
    usuario_id: int, pergunta: str, historico_chat: str
) -> tuple[str, dict]:
  """Especialista focado em fluxo de caixa, despesas, Supermercado vs Delivery e metas (SQL + RAG)."""
  dados = obter_dados_completos_usuario(usuario_id)
  perfil = dados["perfil"]
  df_t = dados["transacoes"]
  df_h = dados["historico"]
  pediu_doc = any(
      k in pergunta.lower()
      for k in ["comprovante", "fatura", "boleto", "pdf", "documento", "nota", "vencimento", "parcela"]
  )
  trechos_docs_rag = (
      buscar_contexto_vetorial(usuario_id, pergunta, limite=4)
      if pediu_doc
      else "Consulta agregada diretamente no PostgreSQL (SQL)."
  )

  renda = perfil["renda_liquida_mensal"]
  reserva_atual = perfil["reserva_emergencia_atual"]
  patrimonio_atual = perfil["patrimonio_total"]
  meta_economia = perfil["meta_economia_mensal"]
  despesas = (
      df_t[df_t["tipo"] == "despesa"] if not df_t.empty else pd.DataFrame()
  )

  system_orcamento = """Você é o Especialista em Controle de Orçamento do Lume Tally.
Ajude o usuário a organizar seus gastos e acompanhar suas metas com tom acolhedor, objetivo e sem julgamentos, usando os números verificados do banco de dados (SQL) e os trechos dos comprovantes enviados (RAG).

REGRAS ESTRITAS DE PRECISÃO E CONCISÃO:
1. NUNCA faça somas de cabeça a partir da lista de lançamentos ou dos trechos de PDF.
2. Use ESTRITAMENTE os totais pré-calculados no bloco DADOS ATUALIZADOS DO BANCO: "Renda Líquida", "Total Despesas", "Saldo Livre do Mês", "Reserva de Emergência Acumulada", "Alimentação (Supermercado/Feira)", "Delivery" e "Total Comida (Supermercado + Delivery)". Ignore qualquer conta numérica anterior que apareça no histórico do chat.
3. NÃO confunda "Saldo Livre do Mês" (sobra da renda mensal) com "Reserva de Emergência Acumulada" (patrimônio já guardado no perfil). Se Reserva de Emergência Acumulada for R$ 0,00, diga claramente que ainda não há reserva acumulada registrada e que o saldo livre do mês pode ser usado para iniciá-la.
4. Ao falar de comida/alimentação, sempre diferencie Supermercado (Alimentação) de Delivery e mostre o valor exato de "Total Comida (Supermercado + Delivery)".
5. MODO RESUMO vs. MODO DETALHADO:
   - Se o bloco "Lançamentos:" NÃO estiver presente no contexto (modo resumo), apresente APENAS o resumo agregado por categoria do bloco "Resumo por Categoria", sem listar itens individuais.
   - Se o bloco "Lançamentos:" ESTIVER presente no contexto (o usuário pediu para detalhar os gastos), liste TODOS os lançamentos individuais do bloco "Lançamentos:" agrupados por categoria com descrição e valor exato (ex: "- Supermercado Paulista: R$ 684,50"), sem repetir itens entre categorias e mantendo os totais exatos do banco.
   - Não use títulos grandes (# ou ##), não repita totais duas vezes e finalize perguntando se ficou claro."""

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
      alim_val = por_cat.get("Alimentação", 0.0)
      deliv_val = por_cat.get("Delivery", 0.0)
    else:
      resumo_cat = "Nenhuma despesa lançada."
      comida_total = 0.0
      alim_val = 0.0
      deliv_val = 0.0

    pediu_detalhe = any(
        k in pergunta.lower()
        for k in ["detalh", "cada", "item", "itens", "lista", "extrato", "quais foram"]
    )
    bloco_lancamentos = (
        f"\nLançamentos:\n{df_t.to_string(index=False)}"
        if (pediu_detalhe and not df_t.empty)
        else ""
    )

    contexto_sql = f"""CLIENTE: {perfil['nome']} | Objetivo: {perfil['objetivo_principal']}
Renda Líquida: R$ {renda:.2f} | Total Despesas: R$ {total_despesas:.2f} | Saldo Livre do Mês: R$ {saldo:.2f}
Reserva de Emergência Acumulada: R$ {reserva_atual:.2f} | Patrimônio Total: R$ {patrimonio_atual:.2f} | Meta Economia Mensal: R$ {meta_economia:.2f}
Alimentação (Supermercado/Feira): R$ {alim_val:.2f} | Delivery: R$ {deliv_val:.2f} | Total Comida (Supermercado + Delivery): R$ {comida_total:.2f}
Resumo por Categoria:\n{resumo_cat}{bloco_lancamentos}
Histórico de Metas:\n{df_h.to_string(index=False) if not df_h.empty else 'Nenhum'}"""

  prompt = f"""{system_orcamento}

HISTÓRICO RECENTE DA CONVERSA (apenas contexto conversacional):
{historico_chat}

TRECHOS DE COMPROVANTES E DOCUMENTOS ENVIADOS (PGVECTOR RAG):
{trechos_docs_rag}

DADOS ATUALIZADOS DO BANCO (POSTGRESQL — FONTE ÚNICA DA VERDADE):
{contexto_sql}

Pergunta atual do usuário: {pergunta}"""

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
    res = _parse_json_resiliente(r.json().get("response", "{}"))
    salvar_historico_db(
        usuario_id,
        res.get("topico", "Atendimento"),
        res.get("resumo_interacao", "Sessão financeira realizada."),
        res.get("meta_combinada", "Acompanhar gastos"),
    )
    return True
  except Exception as e:
    logger.warning("Falha ao salvar resumo da sessão: %s", e)
    return False
