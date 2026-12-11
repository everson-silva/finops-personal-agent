from .connection import get_conn
from .repositories import (
    atualizar_renda_usuario,
    criar_usuario,
    inicializar_seed,
    inserir_transacao,
    listar_usuarios,
    obter_dados_completos_usuario,
    obter_indexadores_atuais,
    precisa_atualizar_mercado_hoje,
    registrar_indexadores_mercado,
    salvar_historico_db,
)
from .vector_store import (
    buscar_contexto_vetorial,
    gerar_embedding,
    gerar_embeddings_lote,
    indexar_documento_usuario,
    indexar_ofertas_mercado_lote,
)
