from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
from pathlib import Path
import requests
from database import gerar_embedding, get_conn

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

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
}

HEADERS = {"Accept": "application/json", "User-Agent": "LumeTally-Bot/1.0"}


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
  indexador = remuneracao.get("indexer", "OUTRO")
  perc_cdi = remuneracao.get("indexerPercentage")
  pre = remuneracao.get("preFixedRate")
  pos_adicional = remuneracao.get("postFixedRate")

  if indexador == "CDI" and perc_cdi:
    pct = float(perc_cdi) * 100 if float(perc_cdi) <= 5 else float(perc_cdi)
    equiv_aa = round((pct / 100) * cdi_atual, 2)
    return f"{pct:.0f}% do CDI (equivale a ~{equiv_aa}% a.a. hoje)"

  if indexador == "IPCA" and pos_adicional:
    taxa = (
        float(pos_adicional) * 100
        if float(pos_adicional) < 1
        else float(pos_adicional)
    )
    return f"IPCA + {taxa:.2f}% a.a."

  if indexador == "PRE" and pre:
    taxa = float(pre) * 100 if float(pre) < 1 else float(pre)
    return f"Prefixado {taxa:.2f}% a.a."

  return f"Indexador {indexador}"


def _consultar_endpoint_banco(banco: str, url: str, cdi_hoje: float) -> list[dict]:
  ofertas = []
  try:
    resp = requests.get(f"{url}?page-size=100", headers=HEADERS, timeout=12)
    resp.raise_for_status()
    itens = resp.json().get("data", [])

    for item in itens:
      tipo = item.get("investmentType", "Renda Fixa")
      remun = item.get("interestRate", {})
      taxa_texto = formatar_taxa_legivel(remun, cdi_hoje)
      minimo = item.get("minimumInvestmentAmount", {}).get(
          "amount", "Não informado"
      )
      prazo = item.get("term", {}).get("days", "Não informado")
      isento_ir = tipo in ["LCI", "LCA"]

      ofertas.append({
          "instituicao": banco,
          "produto": tipo,
          "rentabilidade": taxa_texto,
          "isento_ir": isento_ir,
          "aplicacao_minima_brl": minimo,
          "prazo_dias": prazo,
          "descricao_completa": (
              f"{tipo} do {banco} rendendo {taxa_texto}. "
              f"Aplicação mínima: R$ {minimo}. Prazo: {prazo} dias. "
              f"{'Isento de Imposto de Renda.' if isento_ir else 'Incide tabela regressiva de IR.'}"
          ),
      })
  except Exception:
    pass
  return ofertas


def precisa_atualizar_hoje() -> bool:
  """Verifica se já houve coleta de mercado na data de hoje."""
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          "SELECT 1 FROM indexadores_mercado WHERE DATE(data_coleta) = CURRENT_DATE LIMIT 1;"
      )
      return cur.fetchone() is None


def atualizar_base_mercado(forcar: bool = False) -> dict:
  """Executa a coleta BCB + Open Finance, salva JSON e indexa no PostgreSQL + pgvector."""
  if not forcar and not precisa_atualizar_hoje():
    return {"status": "ja_atualizado", "total_ofertas": 0}

  indexadores = buscar_indexadores()
  selic = indexadores["selic_meta_aa"]["valor"]
  cdi_hoje = indexadores["cdi_anualizado_aa"]["valor"]
  ipca = indexadores["ipca_mensal"]["valor"]

  # 1. Coleta endpoints do diretório oficial do Open Finance Brasil
  tarefas = []
  try:
    participantes = requests.get(
        "https://data.directory.openbankingbrasil.org.br/participants",
        headers=HEADERS,
        timeout=20,
    ).json()

    for inst in participantes:
      nome_org = inst.get("OrganisationName", "").upper()
      if not any(alvo in nome_org for alvo in ALVOS):
        continue

      for server in inst.get("AuthorisationServers", []):
        banco = server.get("CustomerFriendlyName", nome_org)
        for resource in server.get("ApiResources", []):
          if resource.get("ApiFamilyType") == "opendata-investments":
            for ep in resource.get("ApiDiscoveryEndpoints", []):
              url = ep.get("ApiEndpoint", "")
              if "bank-fixed-incomes" in url:
                tarefas.append((banco, url))
  except Exception:
    pass

  # 2. Executa consultas aos bancos em paralelo (até 10 workers simultâneos)
  ofertas_achatadas = []
  with ThreadPoolExecutor(max_workers=10) as executor:
    futuros = [
        executor.submit(_consultar_endpoint_banco, banco, url, cdi_hoje)
        for banco, url in tarefas
    ]
    for futuro in as_completed(futuros):
      ofertas_achatadas.extend(futuro.result())

  # 3. Salva snapshot JSON local
  saida = {
      "contexto_mercado": {
          "data_coleta": datetime.now().strftime("%Y-%m-%d %H:%M"),
          "selic_atual_aa": f"{selic}%",
          "cdi_atual_aa": f"{cdi_hoje}%",
          "ipca_ultimo_mes": f"{ipca}%",
      },
      "total_ofertas": len(ofertas_achatadas),
      "ofertas": ofertas_achatadas,
  }
  with open(DATA_DIR / "base_agente_renda_fixa.json", "w", encoding="utf-8") as f:
    json.dump(saida, f, ensure_ascii=False, indent=2)

  # 4. Persiste indexadores e renova vetores de mercado no PostgreSQL + pgvector
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute("""
          CREATE TABLE IF NOT EXISTS indexadores_mercado (
              id SERIAL PRIMARY KEY,
              data_coleta TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              selic_meta_aa NUMERIC(8, 4),
              cdi_anualizado_aa NUMERIC(8, 4),
              ipca_mensal NUMERIC(8, 4)
          );
      """)
      cur.execute(
          """
          INSERT INTO indexadores_mercado (selic_meta_aa, cdi_anualizado_aa, ipca_mensal)
          VALUES (%s, %s, %s);
          """,
          (selic, cdi_hoje, ipca),
      )

      if ofertas_achatadas:
        # Remove apenas os vetores antigos do Open Finance para substituir pelos do dia
        cur.execute(
            "DELETE FROM documentos_vetoriais WHERE usuario_id IS NULL AND fonte LIKE 'openfinance_%';"
        )
        for idx, oferta in enumerate(ofertas_achatadas):
          texto_doc = oferta["descricao_completa"]
          emb = gerar_embedding(texto_doc)
          if emb is not None:
            cur.execute(
                """
                INSERT INTO documentos_vetoriais (usuario_id, fonte, conteudo, embedding)
                VALUES (NULL, %s, %s, %s);
                """,
                (f"openfinance_{oferta['instituicao']}_{idx}", texto_doc, emb),
            )

  return {
      "status": "atualizado",
      "total_ofertas": len(ofertas_achatadas),
      "selic": selic,
      "cdi": cdi_hoje,
      "ipca": ipca,
  }


if __name__ == "__main__":
  print(atualizar_base_mercado(forcar=True))