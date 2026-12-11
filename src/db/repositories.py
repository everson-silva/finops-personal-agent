import json
import pandas as pd
from config import SEED_DIR
from .connection import get_conn
from .vector_store import gerar_embeddings_lote


def inicializar_seed():
  """Popula o banco uma única vez com os dados iniciais de data/seed/."""
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute("SELECT id FROM usuarios WHERE is_demo = TRUE LIMIT 1;")
      if cur.fetchone() is None and (SEED_DIR / "perfil_usuario.json").exists():
        with open(SEED_DIR / "perfil_usuario.json", encoding="utf-8") as f:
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

        if (SEED_DIR / "contas_fixas.csv").exists():
          df_fixas = pd.read_csv(SEED_DIR / "contas_fixas.csv")
          for _, row in df_fixas.iterrows():
            desc = row.get("descricao") or row.get("conta") or "Conta Fixa"
            cur.execute(
                """
                INSERT INTO transacoes (usuario_id, origem, tipo, categoria, descricao, valor)
                VALUES (%s, 'conta_fixa', 'despesa', %s, %s, %s);
                """,
                (demo_id, row["categoria"], desc, float(row["valor"])),
            )

        if (SEED_DIR / "fatura_cartao.csv").exists():
          df_cartao = pd.read_csv(SEED_DIR / "fatura_cartao.csv")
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

        if (SEED_DIR / "historico_interacoes.csv").exists():
          df_hist = pd.read_csv(SEED_DIR / "historico_interacoes.csv")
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

      cur.execute(
          "SELECT COUNT(*) FROM documentos_vetoriais WHERE usuario_id IS NULL AND fonte LIKE 'conceitos_%';"
      )
      if (
          cur.fetchone()[0] == 0
          and (SEED_DIR / "conceitos_financeiros.json").exists()
      ):
        with open(SEED_DIR / "conceitos_financeiros.json", encoding="utf-8") as f:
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
  origem_limpa = str(origem or "documento")[:30]
  tipo_limpo = str(tipo or "despesa")[:20]
  categoria_limpa = str(categoria or "Outros")[:60]
  descricao_limpa = str(descricao or "Lançamento")[:200]
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          """
          INSERT INTO transacoes (usuario_id, origem, tipo, categoria, descricao, valor)
          VALUES (%s, %s, %s, %s, %s, %s);
          """,
          (
              usuario_id,
              origem_limpa,
              tipo_limpo,
              categoria_limpa,
              descricao_limpa,
              valor,
          ),
      )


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


def precisa_atualizar_mercado_hoje() -> bool:
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          "SELECT 1 FROM indexadores_mercado WHERE DATE(data_coleta) = CURRENT_DATE LIMIT 1;"
      )
      return cur.fetchone() is None


def registrar_indexadores_mercado(selic: float, cdi: float, ipca: float):
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          """
          INSERT INTO indexadores_mercado (selic_meta_aa, cdi_anualizado_aa, ipca_mensal)
          VALUES (%s, %s, %s);
          """,
          (selic, cdi, ipca),
      )


def obter_indexadores_atuais() -> dict:
  with get_conn() as conn:
    with conn.cursor() as cur:
      cur.execute(
          """
          SELECT data_coleta, selic_meta_aa, cdi_anualizado_aa, ipca_mensal
          FROM indexadores_mercado
          ORDER BY id DESC LIMIT 1;
          """
      )
      row = cur.fetchone()
      if row:
        return {
            "data_coleta": row[0].strftime("%d/%m/%Y %H:%M"),
            "selic": float(row[1]),
            "cdi": float(row[2]),
            "ipca": float(row[3]),
        }
  return {"data_coleta": "Não coletado", "selic": 0.0, "cdi": 0.0, "ipca": 0.0}
