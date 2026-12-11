CREATE EXTENSION IF NOT EXISTS vector;

-- Tabela de Usuários
CREATE TABLE IF NOT EXISTS usuarios (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(120) NOT NULL,
    idade INT,
    profissao VARCHAR(120),
    nivel_conhecimento VARCHAR(50) DEFAULT 'Iniciante',
    renda_liquida_mensal NUMERIC(12, 2) DEFAULT 0.00,
    objetivo_principal TEXT,
    patrimonio_total NUMERIC(12, 2) DEFAULT 0.00,
    reserva_emergencia_atual NUMERIC(12, 2) DEFAULT 0.00,
    meta_economia_mensal NUMERIC(12, 2) DEFAULT 0.00,
    is_demo BOOLEAN DEFAULT FALSE,
    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Tabela de Transações (Receitas, Contas Fixas e Cartão)
CREATE TABLE IF NOT EXISTS transacoes (
    id SERIAL PRIMARY KEY,
    usuario_id INT REFERENCES usuarios(id) ON DELETE CASCADE,
    data_lancamento DATE DEFAULT CURRENT_DATE,
    origem VARCHAR(30) NOT NULL, -- 'conta_fixa', 'cartao', 'chat', 'documento'
    tipo VARCHAR(20) NOT NULL,   -- 'receita' ou 'despesa'
    categoria VARCHAR(60) NOT NULL,
    descricao VARCHAR(200) NOT NULL,
    valor NUMERIC(12, 2) NOT NULL
);

-- Tabela de Memória de Sessões (Histórico Consolidado)
CREATE TABLE IF NOT EXISTS historico_interacoes (
    id SERIAL PRIMARY KEY,
    usuario_id INT REFERENCES usuarios(id) ON DELETE CASCADE,
    data_registro DATE DEFAULT CURRENT_DATE,
    topico VARCHAR(120) NOT NULL,
    resumo_interacao TEXT NOT NULL,
    meta_combinada TEXT
);

-- Tabela Vetorial para RAG (Documentos PDF/OCR e Conceitos Financeiros)
-- 768 dimensões é o padrão do modelo nomic-embed-text no Ollama
CREATE TABLE IF NOT EXISTS documentos_vetoriais (
    id SERIAL PRIMARY KEY,
    usuario_id INT REFERENCES usuarios(id) ON DELETE CASCADE, -- NULL = base educativa global
    fonte VARCHAR(150) NOT NULL,
    conteudo TEXT NOT NULL,
    embedding vector(768),
    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- taxa Selic, CDI e IPCA do dia de forma determinística
CREATE TABLE IF NOT EXISTS indexadores_mercado (
    id SERIAL PRIMARY KEY,
    data_coleta TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    selic_meta_aa NUMERIC(8, 4),
    cdi_anualizado_aa NUMERIC(8, 4),
    ipca_mensal NUMERIC(8, 4)
);

CREATE INDEX IF NOT EXISTS idx_docs_embedding 
ON documentos_vetoriais USING hnsw (embedding vector_cosine_ops);