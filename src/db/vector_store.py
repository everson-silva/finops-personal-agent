import requests
from config import (
    EMBED_MODEL,
    OLLAMA_EMBED_URL,
    OLLAMA_LEGACY_EMBED_URL,
)
from .connection import get_conn


def gerar_embedding(texto: str) -> list[float] | None:
  """Gera o embedding de um único texto (usado nas consultas do chat)."""
  resultado = gerar_embeddings_lote([texto])
  return resultado[0] if resultado else None


def gerar_embeddings_lote(
    textos: list[str], batch_size: int = 128
) -> list[list[float] | None]:
  """Gera embeddings em lote via /api/embed do Ollama com fallback unitário."""
  if not textos:
    return []

  todos_embeddings: list[list[float] | None] = []

  for i in range(0, len(textos), batch_size):
    lote = textos[i : i + batch_size]
    try:
      r = requests.post(
          OLLAMA_EMBED_URL,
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

    # Fallback para versões anteriores do Ollama
    for texto in lote:
      try:
        r_single = requests.post(
            OLLAMA_LEGACY_EMBED_URL,
            json={"model": EMBED_MODEL, "prompt": texto},
            timeout=30,
        )
        r_single.raise_for_status()
        todos_embeddings.append(r_single.json().get("embedding"))
      except Exception:
        todos_embeddings.append(None)

  return todos_embeddings


def indexar_documento_usuario(usuario_id: int, fonte: str, texto: str) -> int:
  """Divide o texto de PDF/OCR em chunks e indexa em lote no pgvector."""
  chunks = [
      texto[i : i + 800]
      for i in range(0, len(texto), 700)
      if texto[i : i + 800].strip()
  ]
  if not chunks:
    return 0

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
  return len(registros)


def indexar_ofertas_mercado_lote(ofertas: list[dict]) -> int:
  """Substitui e indexa em lote as ofertas diárias (Tesouro + Open Finance) no pgvector."""
  if not ofertas:
    return 0

  textos = [o["descricao_completa"] for o in ofertas]
  embeddings = gerar_embeddings_lote(textos, batch_size=128)

  registros = []
  for idx, (oferta, texto, emb) in enumerate(zip(ofertas, textos, embeddings)):
    if emb is not None:
      fonte_tag = (
          f"mercado_{oferta['categoria']}_{oferta['instituicao']}_{idx}"
      )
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


def buscar_contexto_vetorial(
    usuario_id: int, pergunta: str, limite: int = 5
) -> str:
  """Busca semântica no pgvector priorizando documentos do usuário e complementando com base global."""
  emb = gerar_embedding(pergunta)
  resultados = []
  with get_conn() as conn:
    with conn.cursor() as cur:
      if emb is not None:
        cur.execute(
            """
            SELECT fonte, conteudo
            FROM documentos_vetoriais
            WHERE usuario_id = %s
            ORDER BY embedding <=> %s::vector
            LIMIT %s;
            """,
            (usuario_id, emb, limite),
        )
        resultados.extend(cur.fetchall())
        cur.execute(
            """
            SELECT fonte, conteudo
            FROM documentos_vetoriais
            WHERE usuario_id IS NULL
            ORDER BY embedding <=> %s::vector
            LIMIT %s;
            """,
            (emb, limite),
        )
        resultados.extend(cur.fetchall())
      else:
        cur.execute(
            """
            SELECT fonte, conteudo
            FROM documentos_vetoriais
            WHERE usuario_id = %s OR usuario_id IS NULL
            LIMIT %s;
            """,
            (usuario_id, limite * 2),
        )
        resultados.extend(cur.fetchall())

  if not resultados:
    return "Nenhum trecho complementar encontrado."
  return "\n".join(f"[{r[0]}]: {r[1]}" for r in resultados)
