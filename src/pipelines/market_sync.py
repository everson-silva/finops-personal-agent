from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
import logging
from pathlib import Path
import sys
import requests
import urllib3

# Permite execução direta via CLI: python src/pipelines/market_sync.py
SRC_ROOT = Path(__file__).resolve().parent.parent
if str(SRC_ROOT) not in sys.path:
  sys.path.insert(0, str(SRC_ROOT))

from config import DATA_DIR  # noqa: E402
from db import (  # noqa: E402
    indexar_ofertas_mercado_lote,
    precisa_atualizar_mercado_hoje,
    registrar_indexadores_mercado,
)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)

SERIES_BCB = {
    "selic_meta_aa": 432,
    "cdi_anualizado_aa": 4389,
    "ipca_mensal": 433,
}

ALVOS = {
    "ITAU",
    "BRADESCO",
    "BANCO DO BRASIL",
    "SANTANDER",
    "CAIXA",
    "BTG",
    "INTER",
    "NUBANK",
    "XP",
    "C6",
    "SAFRA",
    "DAYCOVAL",
    "SOFISA",
    "ABC",
    "BMG",
    "RICO",
    "GENIAL",
    "AGORA",
}

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        " (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.tesourodireto.com.br/titulos/precos-e-taxas.htm",
}


def buscar_indexadores() -> dict:
  dados = {}
  for nome, codigo in SERIES_BCB.items():
    url = (
        f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados/ultimos/1?formato=json"
    )
    try:
      r = requests.get(url, headers=HEADERS, timeout=10).json()[0]
      dados[nome] = {"valor": float(r["valor"]), "data": r["data"]}
    except Exception:
      dados[nome] = {"valor": 0.0, "data": "indisponivel"}
  return dados


def formatar_taxa_legivel(remuneracao: dict, cdi_atual: float) -> str:
  indexador = str(remuneracao.get("indexer", "OUTRO")).upper()
  perc_cdi = remuneracao.get("indexerPercentage")
  pre = remuneracao.get("preFixedRate")
  pos_adicional = remuneracao.get("postFixedRate")

  if "CDI" in indexador:
    if pos_adicional and float(pos_adicional) > 0:
      spread = (
          float(pos_adicional) * 100
          if float(pos_adicional) < 1
          else float(pos_adicional)
      )
      return f"CDI + {spread:.2f}% a.a."
    if perc_cdi:
      pct = float(perc_cdi) * 100 if float(perc_cdi) <= 5 else float(perc_cdi)
      equiv_aa = round((pct / 100) * cdi_atual, 2)
      return f"{pct:.0f}% do CDI (equivale a ~{equiv_aa}% a.a. hoje)"

  if "IPCA" in indexador and pos_adicional:
    taxa = (
        float(pos_adicional) * 100
        if float(pos_adicional) < 1
        else float(pos_adicional)
    )
    return f"IPCA + {taxa:.2f}% a.a."

  if "PRE" in indexador and pre:
    taxa = float(pre) * 100 if float(pre) < 1 else float(pre)
    return f"Prefixado {taxa:.2f}% a.a."

  return f"Indexador {indexador}"


def gerar_catalogo_referencia_didatico(selic: float, cdi_hoje: float) -> list[dict]:
  """Fallback didático caso endpoints Open Finance estejam bloqueados por WAF/mTLS."""
  selic_ref = selic if selic > 0 else 13.75
  cdi_ref = cdi_hoje if cdi_hoje > 0 else 13.65
  return [
      {
          "categoria": "Tesouro Direto",
          "instituicao": "Tesouro Nacional (Referência Didática)",
          "produto": "Tesouro Selic",
          "emissor": "Governo Federal",
          "rentabilidade": f"Selic ({selic_ref:.2f}% a.a.) + 0,05% a.a.",
          "isento_ir": False,
          "aplicacao_minima_brl": 150.0,
          "vencimento_ou_prazo": "Liquidez Diária (D+1)",
          "descricao_completa": (
              f"Título Público Tesouro Selic rendendo Selic ({selic_ref:.2f}% a.a.) + 0,05% a.a. "
              "Liquidez diária garantida pelo Tesouro Nacional, baixo risco soberano, "
              "ideal para estudo de reserva de emergência. Incide tabela regressiva de IR (22,5% a 15%)."
          ),
      },
      {
          "categoria": "Renda Fixa Bancária",
          "instituicao": "Bancos Comerciais (Referência Didática)",
          "produto": "CDB Liquidez Diária 100% CDI",
          "emissor": "Instituição Bancária",
          "rentabilidade": f"100% do CDI (equivale a ~{cdi_ref:.2f}% a.a. hoje)",
          "isento_ir": False,
          "aplicacao_minima_brl": 100.0,
          "vencimento_ou_prazo": "Liquidez Diária (resgate imediato)",
          "descricao_completa": (
              f"CDB de Liquidez Diária rendendo 100% do CDI (~{cdi_ref:.2f}% a.a.). "
              "Possui garantia do FGC até R$ 250 mil por CPF e instituição, resgate diário e "
              "incidência da tabela regressiva de IR."
          ),
      },
      {
          "categoria": "Renda Fixa Bancária",
          "instituicao": "Bancos Comerciais (Referência Didática)",
          "produto": "LCI / LCA Pós-fixada 92% CDI",
          "emissor": "Instituição Bancária",
          "rentabilidade": f"92% do CDI (equivale a ~{round(cdi_ref * 0.92, 2):.2f}% a.a. líquido)",
          "isento_ir": True,
          "aplicacao_minima_brl": 1000.0,
          "vencimento_ou_prazo": "Carência mínima regulatória (9 a 12 meses)",
          "descricao_completa": (
              f"LCI/LCA (Letra de Crédito Imobiliário / do Agronegócio) rendendo 92% do CDI "
              f"(~{round(cdi_ref * 0.92, 2):.2f}% a.a. livre de impostos). "
              "Isento de Imposto de Renda para Pessoa Física e protegido pelo FGC, porém exige "
              "respeitar o prazo de carência antes do resgate."
          ),
      },
      {
          "categoria": "Crédito Privado",
          "instituicao": "Securitizadoras / Empresas (Referência Didática)",
          "produto": "CRI / CRA / Debênture Incentivada IPCA+",
          "emissor": "Empresas Privadas",
          "rentabilidade": "IPCA + 6,50% a.a.",
          "isento_ir": True,
          "aplicacao_minima_brl": 1000.0,
          "vencimento_ou_prazo": "Médio/Longo Prazo (3 a 7 anos)",
          "descricao_completa": (
              "Títulos de Crédito Privado (CRI, CRA e Debêntures Incentivadas) indexados à inflação "
              "(IPCA + taxa prefixada). Isentos de IR para Pessoa Física, mas NÃO possuem garantia "
              "do FGC e têm maior risco de crédito e menor liquidez."
          ),
      },
  ]


def buscar_tesouro_direto() -> list[dict]:
  url = (
      "https://www.tesourodireto.com.br/json/br/com/b3/tesourodireto/service/api/treasurybondsinfo.json"
  )
  ofertas_tesouro = []
  try:
    r = requests.get(url, headers=HEADERS, timeout=15, verify=False)
    if r.status_code == 200 and r.text.strip().startswith("{"):
      resp = r.json()
      lista_titulos = resp.get("response", {}).get("TrsrBdTradgList", [])

      for item in lista_titulos:
        titulo = item.get("TrsrBd", {})
        taxa_compra = float(titulo.get("anulInvstmtRate", 0) or 0)
        nome = titulo.get("nm", "Tesouro Direto")

        if taxa_compra == 0 and "Selic" not in nome:
          continue

        vencimento = titulo.get("mtrtyDt", "")[:10]
        minimo = float(titulo.get("minInvstmtAmt", 0) or 0)
        pu = float(titulo.get("untrInvstmtVal", 0) or 0)

        taxa_str = (
            f"Selic + {taxa_compra:.4f}% a.a."
            if "Selic" in nome
            else (
                f"IPCA + {taxa_compra:.2f}% a.a."
                if "IPCA" in nome or "Renda+" in nome or "Educa+" in nome
                else f"Prefixado {taxa_compra:.2f}% a.a."
            )
        )

        ofertas_tesouro.append({
            "categoria": "Tesouro Direto",
            "instituicao": "Tesouro Nacional (Todas as Corretoras)",
            "produto": nome,
            "emissor": "Governo Federal",
            "rentabilidade": taxa_str,
            "isento_ir": False,
            "aplicacao_minima_brl": minimo,
            "vencimento_ou_prazo": vencimento,
            "descricao_completa": (
                f"Título Público {nome} (Tesouro Direto) rendendo {taxa_str}. "
                f"Investimento mínimo: R$ {minimo:.2f} (Preço Unitário: R$ {pu:.2f}). "
                f"Vencimento em {vencimento}. Liquidez diária garantida pelo Tesouro Nacional. Incide tabela regressiva de IR."
            ),
        })
  except Exception as e:
    logger.warning("Portal Tesouro Direto indisponível: %s", e)

  return ofertas_tesouro


def _consultar_endpoint_of(
    banco: str, categoria: str, url: str, cdi_hoje: float
) -> list[dict]:
  ofertas = []
  # No Open Finance Brasil, APIs de dados abertos são /open-banking/opendata-investments/v1/...
  # Endpoints /open-banking/bank-fixed-incomes/v1/... são transacionais (exigem mTLS/consentimento -> HTTP 400).
  urls_tentativa = [url]
  if "/opendata-investments/" not in url:
    for segmento in ("bank-fixed-incomes", "credit-fixed-incomes", "treasure-titles"):
      if f"/open-banking/{segmento}/" in url:
        urls_tentativa.insert(
            0,
            url.replace(
                f"/open-banking/{segmento}/",
                f"/open-banking/opendata-investments/v1/{segmento.replace('-incomes', '-investments')}",
            ),
        )

  for candidato in urls_tentativa:
    try:
      sep = "&" if "?" in candidato else "?"
      resp = requests.get(
          f"{candidato}{sep}page-size=100",
          headers=HEADERS,
          timeout=12,
          verify=False,
      )
      if resp.status_code != 200:
        continue
      itens = resp.json().get("data", [])
      if not itens:
        continue

      for item in itens:
        tipo = (
            item.get("investmentType")
            or item.get("bondType")
            or item.get("titleName")
            or categoria
        )
        remun = item.get("interestRate") or item.get("remuneration") or {}
        taxa_texto = formatar_taxa_legivel(remun, cdi_hoje)

        if "OUTRO" in taxa_texto or taxa_texto.startswith("Indexador "):
          continue

        minimo = item.get("minimumInvestmentAmount", {}).get(
            "amount", "Não informado"
        )
        prazo = (
            item.get("term", {}).get("days")
            or item.get("maturityDate")
            or item.get("dueDate", "Não informado")
        )
        emissor = (
            item.get("issuer", {}).get("issuerName")
            or ("Governo Federal" if categoria == "Tesouro Direto" else banco)
        )

        isento_ir = tipo in ["LCI", "LCA", "CRI", "CRA"] or bool(
            item.get("taxExemption")
        )

        ofertas.append({
            "categoria": categoria,
            "instituicao": banco,
            "produto": str(tipo),
            "emissor": str(emissor),
            "rentabilidade": taxa_texto,
            "isento_ir": isento_ir,
            "aplicacao_minima_brl": minimo,
            "vencimento_ou_prazo": str(prazo),
            "descricao_completa": (
                f"{tipo} ({categoria}) distribuído por {banco} (Emissor: {emissor}) "
                f"rendendo {taxa_texto}. Aplicação mínima: R$ {minimo}. "
                f"Prazo/Vencimento: {prazo}. "
                f"{'Isento de Imposto de Renda para Pessoa Física.' if isento_ir else 'Incide tabela regressiva de IR.'}"
            ),
        })
      if ofertas:
        break
    except Exception:
      continue
  return ofertas


def buscar_open_finance(
    cdi_hoje: float, incluir_tesouro: bool = False
) -> list[dict]:
  url_dir = "https://data.directory.openbankingbrasil.org.br/participants"
  rotas_alvo = {
      "bank-fixed-incomes": "Renda Fixa Bancária",
      "credit-fixed-incomes": "Crédito Privado",
  }
  if incluir_tesouro:
    rotas_alvo["treasure-titles"] = "Tesouro Direto"

  tarefas = []
  try:
    r = requests.get(url_dir, headers=HEADERS, timeout=25, verify=False)
    participantes = r.json()
    logger.info(
        "%d instituições encontradas no diretório Open Finance.",
        len(participantes),
    )

    for inst in participantes:
      nome_org = (
          inst.get("OrganisationName", "")
          + " "
          + inst.get("LegalEntityName", "")
      ).upper()
      if not any(alvo in nome_org for alvo in ALVOS):
        continue

      for server in inst.get("AuthorisationServers", []):
        banco = server.get("CustomerFriendlyName") or inst.get(
            "OrganisationName"
        )
        for resource in server.get("ApiResources", []):
          for ep in resource.get("ApiDiscoveryEndpoints", []):
            url = ep.get("ApiEndpoint", "")
            categoria = next(
                (cat for rota, cat in rotas_alvo.items() if rota in url),
                None,
            )
            if categoria:
              tarefas.append((banco, categoria, url))
  except Exception as e:
    logger.warning("Diretório Open Finance indisponível: %s", e)

  logger.info("%d endpoints mapeados. Consultando em paralelo...", len(tarefas))

  ofertas = []
  vistos_tesouro = set()
  vistos_ofertas = set()
  with ThreadPoolExecutor(max_workers=10) as executor:
    futuros = [
        executor.submit(_consultar_endpoint_of, banco, cat, url, cdi_hoje)
        for banco, cat, url in tarefas
    ]
    for futuro in as_completed(futuros):
      for oferta in futuro.result():
        if oferta["categoria"] == "Tesouro Direto":
          chave = f"{oferta['produto']}_{oferta['vencimento_ou_prazo']}"
          if chave in vistos_tesouro:
            continue
          vistos_tesouro.add(chave)
          oferta["instituicao"] = "Tesouro Nacional (Via Open Finance)"
        else:
          chave_of = (
              f"{oferta['instituicao']}_{oferta['produto']}_{oferta['emissor']}_{oferta['rentabilidade']}_{oferta['vencimento_ou_prazo']}"
          )
          if chave_of in vistos_ofertas:
            continue
          vistos_ofertas.add(chave_of)

        ofertas.append(oferta)

  return ofertas


def sincronizar_base_mercado(forcar: bool = False) -> dict:
  if not forcar and not precisa_atualizar_mercado_hoje():
    return {"status": "ja_atualizado"}

  logger.info("1/3 Buscando Selic, CDI e IPCA no Banco Central...")
  indexadores = buscar_indexadores()
  selic = indexadores["selic_meta_aa"]["valor"]
  cdi_hoje = indexadores["cdi_anualizado_aa"]["valor"]
  ipca = indexadores["ipca_mensal"]["valor"]

  logger.info("2/3 Buscando títulos do Tesouro Direto...")
  tesouro = buscar_tesouro_direto()
  usar_fallback_tesouro = len(tesouro) == 0
  if usar_fallback_tesouro:
    logger.info(
        "Portal do Tesouro indisponível. Ativando fallback via Open Finance..."
    )

  logger.info(
      "3/3 Buscando CDB, LCI, LCA, CRI, CRA e Debêntures no Open Finance..."
  )
  ofertas_of = buscar_open_finance(
      cdi_hoje, incluir_tesouro=usar_fallback_tesouro
  )

  todas_ofertas = tesouro + ofertas_of
  if not todas_ofertas:
    logger.warning(
        "APIs externas não retornaram ofertas públicas (HTTP 400/WAF). Carregando catálogo didático ancorado em Selic/CDI reais..."
    )
    todas_ofertas = gerar_catalogo_referencia_didatico(selic, cdi_hoje)

  saida = {
      "contexto_mercado": {
          "data_coleta": datetime.now().strftime("%Y-%m-%d %H:%M"),
          "selic_atual_aa": f"{selic}%",
          "cdi_atual_aa": f"{cdi_hoje}%",
          "ipca_ultimo_mes": f"{ipca}%",
      },
      "resumo_quantitativo": {
          "total_geral": len(todas_ofertas),
          "tesouro_direto": len(
              [o for o in todas_ofertas if o["categoria"] == "Tesouro Direto"]
          ),
          "bancos_e_credito_privado": len(
              [o for o in todas_ofertas if o["categoria"] != "Tesouro Direto"]
          ),
      },
      "ofertas": todas_ofertas,
  }

  DATA_DIR.mkdir(parents=True, exist_ok=True)
  with open(
      DATA_DIR / "base_agente_renda_fixa.json", "w", encoding="utf-8"
  ) as f:
    json.dump(saida, f, ensure_ascii=False, indent=2)

  registrar_indexadores_mercado(selic, cdi_hoje, ipca)
  total_indexados = indexar_ofertas_mercado_lote(todas_ofertas)
  logger.info("%d vetores indexados em lote no pgvector!", total_indexados)

  return {
      "status": "atualizado",
      "total_geral": len(todas_ofertas),
      "total_indexados_pgvector": total_indexados,
      "tesouro_direto": saida["resumo_quantitativo"]["tesouro_direto"],
      "bancos_e_credito_privado": saida["resumo_quantitativo"][
          "bancos_e_credito_privado"
      ],
      "selic": selic,
      "cdi": cdi_hoje,
      "ipca": ipca,
  }


if __name__ == "__main__":
  print(sincronizar_base_mercado(forcar=True))
