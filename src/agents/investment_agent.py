import math
from db import (
    buscar_contexto_vetorial,
    obter_dados_completos_usuario,
    obter_indexadores_atuais,
)
from .llm_client import executar_llm


def calcular_simulacao_didatica(
    aporte_mensal: float, reserva_atual: float, cdi_aa: float, selic_aa: float
) -> str:
  """Gera uma referência matemática determinística de 12 meses para evitar erros de cálculo no LLM."""
  if cdi_aa <= 0 and selic_aa <= 0:
    return "Indexadores indisponíveis para simulação numérica no momento."

  taxa_ref = cdi_aa if cdi_aa > 0 else selic_aa
  base_aporte = aporte_mensal if aporte_mensal > 0 else 500.0
  # Taxa mensal equivalente: (1 + i_anual)^(1/12) - 1
  i_mensal_100 = (1 + taxa_ref / 100) ** (1 / 12) - 1
  i_mensal_92 = (1 + (taxa_ref * 0.92) / 100) ** (1 / 12) - 1

  # Valor futuro de aportes mensais regulares por 12 meses + reserva atual corrigida
  vf_100_bruto = reserva_atual * ((1 + i_mensal_100) ** 12) + base_aporte * (
      ((1 + i_mensal_100) ** 12 - 1) / i_mensal_100
  )
  total_investido = reserva_atual + (base_aporte * 12)
  lucro_bruto_100 = max(0.0, vf_100_bruto - total_investido)
  # Alíquota média ponderada aproximada de IR em 12 meses (entre 20% e 17,5% -> ~18,75%)
  ir_estimado = lucro_bruto_100 * 0.1875
  vf_100_liquido = vf_100_bruto - ir_estimado

  vf_92_isento = reserva_atual * ((1 + i_mensal_92) ** 12) + base_aporte * (
      ((1 + i_mensal_92) ** 12 - 1) / i_mensal_92
  )

  return (
      f"Base de cálculo didático (12 meses, partindo de R$ {reserva_atual:.2f} + "
      f"R$ {base_aporte:.2f}/mês = R$ {total_investido:.2f} aportados, CDI ref. {taxa_ref:.2f}% a.a.):\n"
      f"- Cenário A (100% do CDI tributado, ex: Tesouro Selic / CDB): Bruto ~R$ {vf_100_bruto:.2f} | "
      f"Líquido estimado após IR regressivo ~R$ {vf_100_liquido:.2f}\n"
      f"- Cenário B (92% do CDI isento de IR, ex: LCI / LCA): Líquido ~R$ {vf_92_isento:.2f}"
  )


def agente_educador_investimentos(
    usuario_id: int, pergunta: str, historico_chat: str
) -> tuple[str, dict]:
  """Especialista em educação sobre investimentos com simulação comparativa didática."""
  dados_usuario = obter_dados_completos_usuario(usuario_id)
  perfil = dados_usuario["perfil"]
  indexadores = obter_indexadores_atuais()
  trechos_mercado_rag = buscar_contexto_vetorial(usuario_id, pergunta, limite=6)

  aporte_ref = (
      perfil["meta_economia_mensal"]
      if perfil["meta_economia_mensal"] > 0
      else round(perfil["renda_liquida_mensal"] * 0.10, 2)
  )
  simulacao_ref = calcular_simulacao_didatica(
      aporte_mensal=aporte_ref,
      reserva_atual=perfil["reserva_emergencia_atual"],
      cdi_aa=indexadores["cdi"],
      selic_aa=indexadores["selic"],
  )

  system_investimentos = """Você é o Especialista em Educação sobre Investimentos do Lume Tally.

OBJETIVO:
Ensinar conceitos de investimentos e explicar como funcionam produtos financeiros das 3 classes disponíveis na base, usando os indexadores oficiais do Banco Central, exemplos reais do Open Finance e simulações comparativas didáticas (bruto vs. líquido) ancoradas no perfil do usuário.

GLOSSÁRIO OBRIGATÓRIO (NUNCA CONFUNDA OU INVENTE OUTRO SIGNIFICADO):
- Indexador: índice econômico usado como referência para corrigir o rendimento de uma aplicação (ex: Selic, CDI ou IPCA).
- Selic: taxa básica de juros da economia brasileira definida pelo Banco Central.
- CDI: Certificado de Depósito Interbancário (taxa de empréstimos entre bancos que serve de referência de rentabilidade).
- IPCA: Índice Nacional de Preços ao Consumidor Amplo (mede a inflação oficial do país).
- CDB: Certificado de Depósito Bancário (título emitido por bancos para captar recursos, com garantia do FGC e incidência de IR regressivo).
- RDB: Recibo de Depósito Bancário (similar ao CDB, inegociável antes do vencimento, com garantia do FGC e IR regressivo).
- LCI / LCA: Letra de Crédito Imobiliário / Letra de Crédito do Agronegócio (emitidas por bancos, garantia do FGC e isentas de IR para Pessoa Física).
- CRI / CRA: Certificado de Recebíveis Imobiliários / do Agronegócio (crédito privado emitido por securitizadoras, isentos de IR para PF, sem garantia do FGC).
- Debêntures: títulos de dívida emitidos por empresas privadas para financiar seus projetos (sem garantia do FGC).

REGRAS ESTRITAS:
1. NUNCA RECOMENDE: Jamais diga qual banco, corretora, empresa emissora ou título específico o usuário deve comprar, nem monte carteiras.
2. MODO SIMULAÇÃO COMPARATIVA EDUCATIVA: Sempre que o usuário perguntar "qual rende mais?", "onde devo investir?" ou comparar modalidades (ex: CDB vs LCI/LCA, Tesouro Selic vs CDB), explicite primeiro o capital total aportado (reserva atual + soma dos 12 aportes mensais) e apresente a simulação didática lado a lado usando os números pré-calculados abaixo (rendimento bruto vs. líquido após IR regressivo, liquidez e garantia do FGC) sem indicar qual escolher.
3. DADOS E MATEMÁTICA EXATA: Use estritamente os valores de Selic, CDI, IPCA, a simulação pré-calculada e as ofertas reais recuperadas no contexto. Nunca faça contas de cabeça diferentes dos números fornecidos.
4. TOM E ESTRUTURA: Linguagem simples, acolhedora, sem jargões difíceis, no máximo 3 parágrafos curtos, sempre encerrando com uma pergunta para checar se o usuário entendeu."""

  prompt = f"""{system_investimentos}

PERFIL DO ALUNO (PARA EXEMPLOS NUMÉRICOS):
- Nome: {perfil['nome']}
- Renda líquida mensal: R$ {perfil['renda_liquida_mensal']:.2f}
- Reserva de emergência atual: R$ {perfil['reserva_emergencia_atual']:.2f}
- Meta de economia mensal: R$ {perfil['meta_economia_mensal']:.2f}
- Objetivo: {perfil['objetivo_principal']}

SIMULAÇÃO COMPARATIVA PRÉ-CALCULADA (PYTHON DETERMINÍSTICO):
{simulacao_ref}

INDICADORES OFICIAIS DO MERCADO (BCB - Coletado em {indexadores['data_coleta']}):
- Taxa Selic Meta: {indexadores['selic']}% a.a.
- CDI Anualizado: {indexadores['cdi']}% a.a.
- IPCA (último mês): {indexadores['ipca']}%

EXEMPLOS DE TÍTULOS E CONCEITOS RECUPERADOS (PGVECTOR RAG - TESOURO DIRETO, BANCOS & CRÉDITO PRIVADO):
{trechos_mercado_rag}

HISTÓRICO RECENTE DA CONVERSA:
{historico_chat}

Pergunta do usuário: {pergunta}"""

  return executar_llm(prompt)
