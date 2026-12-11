import json
import os
from pathlib import Path
import pandas as pd
import psycopg
from pgvector.psycopg import register_vector
import requests

DB_DSN = os.getenv(
    "DATABASE_URL",
    "postgresql://lume_user:lume_password@localhost:5432/lume_tally",
)
OLLAMA_BASE_URL = "http://localhost:11434"
EMBED_MODEL = "nomic-embed-text"

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


def get_conn():
  conn = psycopg.connect(DB_DSN, autocommit=True)
  register_vector(conn)
  return conn


def gerar_embedding(texto: str) -> list[float] | None:
  """Gera o embedding de um único texto (usado nas perguntas do chat)."""
  resultado = gerar_embeddings_lote([texto])
  return resultado[0] if resultado else None


def gerar_embeddings_lote(
    textos: list[str], batch_size: int = 128
) -> list[list[float] | None]:
  """Gera embeddings em lote via /api/embed do Ollama (muito mais rápido para centenas de ofertas)."""
  if not textos:
    return []

  todos_embeddings: list[list[float] | None] = []

  for i in range(0, len(textos), batch_size):
    lote = textos[i : i + batch_size]
    try:
      r = requests.post(
          f"{OLLAMA_BASE_URL}/api/embed",
          json={"model": EMBED_MODEL, "input": lote},
          timeout=60,
      )
      r.raise_for_status()
      embs = r.json().get("embeddings", [])
      if len(embs) == len(lote):
        todos_embeddings.extend(embs)
        continue
    except Exception:
      pass

    # Fallback para versões antigas do Ollama (/api/embeddings item a item)
    for texto in lote:
      try:
        r_single = requests.post(
            f"{OLLAMA_BASE_URL}/api/embeddings",
            json={"model": EMBED_MODEL, "prompt": texto},
            timeout=30,
        )
        r_single.raise_for_status()
        todos_embeddings.append(r_single.json().get("embedding"))
      except Exception:
        todos_embeddings.append(None)

  return todos_embeddings


def inicializar_seed():
  """Popula o banco uma única vez com os dados da pasta data/ (Demo Lucas + Conceitos)."""
  with get_conn() as conn:
    with conn.cursor() as cur:
      # 1. Verifica se já existe usuário demo
      cur.execute("SELECT id FROM usuarios WHERE is_demo = TRUE LIMIT 1;")
      if cur.fetchone() is None and (DATA_DIR / "perfil_usuario.json").exists():
        with open(DATA_DIR / "perfil_usuario.json", encoding="utf-8") as f:
          p = json.load(f)

        cur.execute(
            """
            INSERT INTO usuarios (
                nome, idade, profissao, nivel_conhecimento, renda_liquida_mensal,
                objetivo_principal, patrimonio_total, reserva_emergencia_atual,
                meta_economia_mensal, is_demo
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
            RETURNING id;
            """,
            (
                p["nome"],
                p["idade"],
                p["profissao"],
                p["nivel_conhecimento_financeiro"],
                p["renda_liquida_mensal"],
                p["objetivo_principal"],
                p["patrimonio_total"],
                p["reserva_emergencia_atual"],
                p["meta_economia_mensal"],
            ),
        )
        demo_id = cur.fetchone()[0]

        # Migra contas_fixas.csv
        if (DATA_DIR / "contas_fixas.csv").exists():
          df_fixas = pd.read_csv(DATA_DIR / "contas_fixas.csv")
          for _, row in df_fixas.iterrows():
            desc = row.get("descricao") or row.get("conta") or "Conta Fixa"
            cur.execute(
                """
                INSERT INTO transacoes (usuario_id, origem, tipo, categoria, descricao, valor)
                VALUES (%s, 'conta_fixa', 'despesa', %s, %s, %s);
                """,
                (demo_id, row["categoria"], desc, float(row["valor"])),
            )

        # Migra fatura_cartao.csv
        if (DATA_DIR / "fatura_cartao.csv").exists():
          df_cartao = pd.read_csv(DATA_DIR / "fatura_cartao.csv")
          for _, row in df_cartao.iterrows():
            desc = (
                row.get("descricao")
                or row.get("estabelecimento")
                or "Compra Cartão"
            )
            cur.execute(
                """
                INSERT INTO transacoes (usuario_id, origem, tipo, categoria, descricao, valor)
                VALUES (%s, 'cartao', 'despesa', %s, %s, %s);
                """,
                (demo_id, row["categoria"], desc, float(row["valor"])),
            )

        # Migra historico_interacoes.csv
        if (DATA_DIR / "historico_interacoes.csv").exists():
          df_hist = pd.read_csv(DATA_DIR / "historico_interacoes.csv")
          for _, row in df_hist.iterrows():
            cur.execute(
                """
                INSERT INTO historico_interacoes (usuario_id, data_registro, topico, resumo_interacao, meta_combinada)
                VALUES (%s, %s, %s, %s, %s);
                """,
                (
                    demo_id,
                    row["data"],
                    row["topico"],
                    row["resumo_interacao"],
                    row["meta_combinada"],
                ),
            )

      # 2. Indexa conceitos_financeiros.json em lote na tabela vetorial (global: usuario_id IS NULL)
      cur.execute(
          "SELECT COUNT(*) FROM documentos_vetoriais WHERE usuario_id IS NULL AND fonte LIKE 'conceitos_%';"
      )
      if (
          cur.fetchone()[0] == 0
          and (DATA_DIR / "conceitos_financeiros.json").exists()
      ):
        with open(DATA_DIR / "conceitos_financeiros.json", encoding="utf-8") as f:
          conceitos = json.load(f)

        itens = conceitos if isinstance(conceitos, list) else [conceitos]
        chunks = [json.dumps(item, ensure_ascii=False) for item in itens]
        embeddings = gerar_embeddings_lote(chunks)

        registros = [
            (f"conceitos_financeiros_{idx}", chunk, emb)
            for idx, (chunk, emb) in enumerate(zip(chunks, embeddings))
            if emb is not None
        ]
        if registros:
          cur.executemany(
              """
              INSERT INTO documentos_vetoriais (usuario_id, fonte, conteudo, embedding)
              VALUES (NULL, %s, %s, %s);
              """,
              registros,
          )


def indexar_ofertas_mercado_lote(ofertas: list[dict]) -> int:
  """Substitui e indexa em lote todas as ofertas de mercado (Tesouro + Open Finance) no pgvector."""
  if not ofertas:
    return 0

  textos = [o["descricao_completa"] for o in ofertas]
  embeddings = gerar_embeddings_lote(textos, batch_size=128)

  registros = []
  for idx, (oferta, texto, emb) in enumerate(zip(ofertas, textos, embeddings)):
    if emb is not None:
      fonte_tag = f"mercado_{oferta['categoria']}_{oferta['instituicao']}_{idx}"
      registros.append((fonte_tag, texto, emb))

  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          "DELETE FROM documentos_vetoriais WHERE usuario_id IS NULL AND fonte LIKE 'mercado_%';"
      )
      if registros:
        cur.executemany(
            """
            INSERT INTO documentos_vetoriais (usuario_id, fonte, conteudo, embedding)
            VALUES (NULL, %s, %s, %s);
            """,
            registros,
        )

  return len(registros)


def listar_usuarios() -> list[dict]:
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          "SELECT id, nome, is_demo FROM usuarios ORDER BY is_demo DESC, nome ASC;"
      )
      return [
          {"id": r[0], "nome": r[1], "is_demo": r[2]} for r in cur.fetchall()
      ]


def criar_usuario(nome: str, renda: float = 0.0, objetivo: str = "") -> int:
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          """
          INSERT INTO usuarios (nome, renda_liquida_mensal, objetivo_principal, is_demo)
          VALUES (%s, %s, %s, FALSE)
          RETURNING id;
          """,
          (
              nome.strip(),
              renda,
              objetivo.strip() or "Organizar finanças pessoais",
          ),
      )
      return cur.fetchone()[0]


def atualizar_renda_usuario(usuario_id: int, nova_renda: float):
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          "UPDATE usuarios SET renda_liquida_mensal = %s WHERE id = %s;",
          (nova_renda, usuario_id),
      )


def inserir_transacao(
    usuario_id: int,
    origem: str,
    tipo: str,
    categoria: str,
    descricao: str,
    valor: float,
):
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          """
          INSERT INTO transacoes (usuario_id, origem, tipo, categoria, descricao, valor)
          VALUES (%s, %s, %s, %s, %s, %s);
          """,
          (usuario_id, origem, tipo, categoria, descricao, valor),
      )


def indexar_documento_usuario(usuario_id: int, fonte: str, texto: str):
  """Divide o texto do PDF/OCR em chunks e salva em lote com embeddings no pgvector."""
  chunks = [
      texto[i : i + 800]
      for i in range(0, len(texto), 700)
      if texto[i : i + 800].strip()
  ]
  if not chunks:
    return

  embeddings = gerar_embeddings_lote(chunks)
  registros = [
      (usuario_id, fonte, chunk, emb)
      for chunk, emb in zip(chunks, embeddings)
      if emb is not None
  ]

  if registros:
    with get_conn() as conn:
      with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO documentos_vetoriais (usuario_id, fonte, conteudo, embedding)
            VALUES (%s, %s, %s, %s);
            """,
            registros,
        )


def buscar_contexto_vetorial(
    usuario_id: int, pergunta: str, limite: int = 3
) -> str:
  """Busca semântica no pgvector (documentos do usuário + base educativa global)."""
  emb = gerar_embedding(pergunta)
  with get_conn() as conn:
    with conn.cursor() as cur:
      if emb is not None:
        cur.execute(
            """
            SELECT fonte, conteudo
            FROM documentos_vetoriais
            WHERE usuario_id = %s OR usuario_id IS NULL
            ORDER BY embedding <=> %s::vector
            LIMIT %s;
            """,
            (usuario_id, emb, limite),
        )
      else:
        cur.execute(
            """
            SELECT fonte, conteudo
            FROM documentos_vetoriais
            WHERE usuario_id = %s OR usuario_id IS NULL
            LIMIT %s;
            """,
            (usuario_id, limite),
        )
      resultados = cur.fetchall()

  if not resultados:
    return "Nenhum trecho complementar encontrado."
  return "\n".join(f"[{r[0]}]: {r[1]}" for r in resultados)


def obter_dados_completos_usuario(usuario_id: int) -> dict:
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          """
          SELECT nome, idade, profissao, nivel_conhecimento, renda_liquida_mensal,
                 objetivo_principal, patrimonio_total, reserva_emergencia_atual,
                 meta_economia_mensal, is_demo
          FROM usuarios WHERE id = %s;
          """,
          (usuario_id,),
      )
      u = cur.fetchone()
      perfil = {
          "nome": u[0],
          "idade": u[1],
          "profissao": u[2],
          "nivel_conhecimento": u[3],
          "renda_liquida_mensal": float(u[4] or 0),
          "objetivo_principal": u[5],
          "patrimonio_total": float(u[6] or 0),
          "reserva_emergencia_atual": float(u[7] or 0),
          "meta_economia_mensal": float(u[8] or 0),
          "is_demo": u[9],
      }

      cur.execute(
          """
          SELECT data_lancamento, origem, tipo, categoria, descricao, valor
          FROM transacoes WHERE usuario_id = %s ORDER BY id DESC;
          """,
          (usuario_id,),
      )
      df_transacoes = pd.DataFrame(
          cur.fetchall(),
          columns=["data", "origem", "tipo", "categoria", "descricao", "valor"],
      )
      if not df_transacoes.empty:
        df_transacoes["valor"] = df_transacoes["valor"].astype(float)

      cur.execute(
          """
          SELECT data_registro, topico, resumo_interacao, meta_combinada
          FROM historico_interacoes WHERE usuario_id = %s ORDER BY id ASC;
          """,
          (usuario_id,),
      )
      df_historico = pd.DataFrame(
          cur.fetchall(),
          columns=["data", "topico", "resumo_interacao", "meta_combinada"],
      )

  return {
      "perfil": perfil,
      "transacoes": df_transacoes,
      "historico": df_historico,
  }


def salvar_historico_db(usuario_id: int, topico: str, resumo: str, meta: str):
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          """
          INSERT INTO historico_interacoes (usuario_id, topico, resumo_interacao, meta_combinada)
          VALUES (%s, %s, %s, %s);
          """,
          (usuario_id, topico, resumo, meta),
      )