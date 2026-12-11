import streamlit as st
from agents import (
    extrair_e_persistir_documento,
    extrair_e_persistir_lancamentos,
    responder_com_roteamento,
    salvar_resumo_sessao,
)
from config import LLM_MODEL
from db import (
    criar_usuario,
    indexar_documento_usuario,
    inicializar_seed,
    listar_usuarios,
    obter_dados_completos_usuario,
)
from pipelines import extrair_texto_arquivo, sincronizar_base_mercado

st.set_page_config(
    page_title="Lume Tally — Assistente Financeiro", page_icon="💡", layout="wide"
)

if "db_inicializado" not in st.session_state:
  try:
    inicializar_seed()
    sincronizar_base_mercado(forcar=False)
    st.session_state.db_inicializado = True
  except Exception as e:
    st.error(
        "Não foi possível conectar ao PostgreSQL. Verifique se o Docker"
        f" (`docker compose up -d`) está rodando. Detalhe: {e}"
    )
    st.stop()

st.title("💡 Lume Tally — Controle de Gastos & Educação Financeira")
st.caption(
    "Arquitetura Multi-Agente Local-First com PostgreSQL + pgvector, BCB, Open"
    f" Finance & Ollama ({LLM_MODEL})"
)

if "mensagens" not in st.session_state:
  st.session_state.mensagens = []
if "usuario_ativo_id" not in st.session_state:
  st.session_state.usuario_ativo_id = None
if "ultimo_agente" not in st.session_state:
  st.session_state.ultimo_agente = "Aguardando pergunta..."
if "arquivos_processados" not in st.session_state:
  st.session_state.arquivos_processados = set()
if "ultima_metrica" not in st.session_state:
  st.session_state.ultima_metrica = {
      "latencia": 0.0,
      "tokens_prompt": 0,
      "tokens_resposta": 0,
      "tokens_total": 0,
  }

with st.sidebar:
  st.header("👤 Seleção de Usuário")
  usuarios = listar_usuarios()
  opcoes = {
      f"{'🧪 [Demo] ' if u['is_demo'] else '👤 '}{u['nome']}": u["id"]
      for u in usuarios
  }
  opcoes["➕ Cadastrar Novo Usuário"] = -1

  escolha_label = st.selectbox("Perfil ativo:", list(opcoes.keys()))
  escolha_id = opcoes[escolha_label]

  if escolha_id == -1:
    with st.form("form_novo_usuario"):
      novo_nome = st.text_input("Nome *", placeholder="Ex: Everson")
      nova_renda = st.number_input(
          "Renda líquida mensal (R$)", min_value=0.0, step=100.0
      )
      novo_obj = st.text_input(
          "Objetivo principal", placeholder="Ex: Montar reserva de emergência"
      )
      if st.form_submit_button("Criar Perfil", use_container_width=True):
        if novo_nome.strip():
          novo_id = criar_usuario(novo_nome, nova_renda, novo_obj)
          st.session_state.usuario_ativo_id = novo_id
          st.session_state.mensagens = []
          st.success(f"Usuário {novo_nome} criado no PostgreSQL!")
          st.rerun()
        else:
          st.warning("Informe um nome para criar o perfil.")
    st.stop()

  if st.session_state.usuario_ativo_id != escolha_id:
    st.session_state.usuario_ativo_id = escolha_id
    st.session_state.mensagens = []
    st.rerun()

  st.divider()
  st.header("📄 Indexar Comprovantes (RAG)")
  arquivos_enviados = st.file_uploader(
      "Upload de PDFs ou Imagens (múltiplos)",
      type=["pdf", "png", "jpg", "jpeg"],
      accept_multiple_files=True,
  )
  if arquivos_enviados:
    novos_arquivos = [
        arq
        for arq in arquivos_enviados
        if f"{escolha_id}_{arq.name}_{arq.size}"
        not in st.session_state.arquivos_processados
    ]
    if novos_arquivos:
      with st.spinner(
          f"Processando {len(novos_arquivos)} comprovante(s) no PostgreSQL + pgvector..."
      ):
        total_itens = 0
        for arq in novos_arquivos:
          chave_arq = f"{escolha_id}_{arq.name}_{arq.size}"
          texto_doc = extrair_texto_arquivo(arq)
          if texto_doc.strip():
            indexar_documento_usuario(escolha_id, arq.name, texto_doc)
            itens_doc = extrair_e_persistir_documento(
                escolha_id, arq.name, texto_doc
            )
            total_itens += len(itens_doc)
            if itens_doc:
              st.toast(
                  f"{arq.name}: " + " | ".join(itens_doc[:3]),
                  icon="📄",
              )
            else:
              st.warning(
                  f"⚠️ `{arq.name}` vetorizado no pgvector, mas nenhum item JSON foi extraído."
              )
          st.session_state.arquivos_processados.add(chave_arq)

        if total_itens > 0:
          st.success(
              f"{len(novos_arquivos)} arquivo(s) processado(s) e {total_itens} lançamento(s) salvos no PostgreSQL!"
          )
          st.rerun()

  # Resumo rápido do estado atual no PostgreSQL para transparência imediata
  dados_sb = obter_dados_completos_usuario(escolha_id)
  df_t_sb = dados_sb["transacoes"]
  qtd_desp = (
      len(df_t_sb[df_t_sb["tipo"] == "despesa"]) if not df_t_sb.empty else 0
  )
  total_desp_sb = (
      df_t_sb[df_t_sb["tipo"] == "despesa"]["valor"].sum()
      if not df_t_sb.empty
      else 0.0
  )
  st.caption(
      f"🗄️ **Banco SQL:** {qtd_desp} despesa(s) | Total: **R$ {total_desp_sb:.2f}**"
  )

  st.divider()
  st.header("📈 Base de Mercado (BCB / Open Finance)")
  if st.button("🔄 Atualizar Taxas Agora", use_container_width=True):
    with st.spinner("Atualizando BCB, Tesouro e Open Finance..."):
      res = sincronizar_base_mercado(forcar=True)
      st.success(f"Base atualizada ({res.get('total_geral', 0)} ofertas)!")

  st.divider()
  st.header("🧠 Memória da Sessão")
  if st.button(
      "💾 Salvar Resumo no Banco",
      use_container_width=True,
      disabled=len(st.session_state.mensagens) == 0,
  ):
    with st.spinner("Consolidando aprendizado no PostgreSQL..."):
      if salvar_resumo_sessao(escolha_id, st.session_state.mensagens):
        st.success("Resumo persistido na tabela `historico_interacoes`!")
      else:
        st.error("Erro ao salvar resumo.")

  st.divider()
  st.header("📊 Observabilidade Local")
  st.info(f"**Rota Ativa:** {st.session_state.ultimo_agente}")
  m = st.session_state.ultima_metrica
  col1, col2 = st.columns(2)
  col1.metric("Latência", f"{m['latencia']:.2f} s")
  col2.metric("Tokens Totais", f"{m['tokens_total']}")
  st.caption(f"Prompt: {m['tokens_prompt']} | Resposta: {m['tokens_resposta']}")

for m in st.session_state.mensagens:
  st.chat_message(m["role"]).write(m["content"])

if pergunta := st.chat_input(
    "Pergunte sobre gastos, lance valores ou tire dúvidas sobre investimentos..."
):
  mensagens_antes = list(st.session_state.mensagens)
  st.session_state.mensagens.append({"role": "user", "content": pergunta})
  st.chat_message("user").write(pergunta)

  with st.spinner("Roteando e consultando PostgreSQL + pgvector..."):
    itens_salvos = extrair_e_persistir_lancamentos(escolha_id, pergunta)
    resposta, metricas, agente_usado = responder_com_roteamento(
        escolha_id, pergunta, mensagens_antes
    )

  if itens_salvos:
    st.toast("Salvo no banco: " + " | ".join(itens_salvos), icon="✅")

  st.session_state.ultimo_agente = agente_usado
  st.session_state.ultima_metrica = metricas
  st.session_state.mensagens.append({"role": "assistant", "content": resposta})
  st.rerun()
