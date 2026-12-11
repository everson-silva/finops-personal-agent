# 💡 Lume Tally — Assistente Financeiro Multi-Agente (Local-First)

Assistente inteligente de organização financeira pessoal e educação sobre investimentos construído com arquitetura **Multi-Agente**, **PostgreSQL 16 + `pgvector`**, **Ollama (`qwen2.5:7b` + `nomic-embed-text`)** e **Streamlit**, integrado às APIs públicas do **Banco Central do Brasil (BCB)**, **Tesouro Direto** e **Open Finance Brasil**.

---

## 🏗️ Arquitetura do Sistema

```mermaid
flowchart TD
    U[Usuário] -->|Chat / PDF / Imagem| UI[Streamlit UI - src/app.py]
    UI -->|Extração JSON| EXT[Extrator de Lançamentos]
    UI -->|OCR / PDF| OCR[src/pipelines/document_ocr.py]
    EXT --> PG[(PostgreSQL 16 + pgvector)]
    OCR --> PG

    ETL[src/pipelines/market_sync.py] -->|Selic, CDI, IPCA| BCB[API Banco Central]
    ETL -->|Títulos Públicos| TD[Tesouro Direto]
    ETL -->|CDB, LCI, LCA, CRI, CRA| OF[Open Finance Brasil]
    ETL -->|Embeddings em Lote| PG

    UI --> RTR[Agente Roteador Contextual]
    RTR -->|ORCAMENTO| AG1[Gestor de Orçamento - SQL]
    RTR -->|INVESTIMENTOS| AG2[Educador de Investimentos - RAG]
    RTR -->|FORA_ESCOPO| GRD[Guardrail de Escopo]

    PG <--> AG1
    PG <--> AG2
```

### Principais Recursos
- **Privacidade Total (Local-First):** Toda a inferência LLM (`qwen2.5:7b`) e geração de embeddings (`nomic-embed-text`) ocorre localmente via Ollama.
- **Arquitetura Multi-Agente com Roteador Contextual:** Separa consultas determinísticas de orçamento (`PostgreSQL`) da educação sobre investimentos (`pgvector` + indicadores BCB/Open Finance), mantendo guardrails estritos de não recomendação de ativos.
- **Lançamento Automático via Linguagem Natural:** Receitas e despesas informadas no chat são estruturadas em JSON e persistidas automaticamente.
- **Ingestão Diária de Mercado:** Sincroniza Selic, CDI, IPCA, títulos do Tesouro Nacional e ofertas de renda fixa bancária e crédito privado com indexação vetorial em lote (`/api/embed`).
- **RAG de Comprovantes (PDF e OCR):** Extrai texto de PDFs e imagens (`pypdf` + `Tesseract OCR`) e indexa chunks no `pgvector` por usuário.
- **Observabilidade Integrada:** Exibe rota ativa, latência por turno e contagem de tokens na interface.

---

## 📁 Estrutura do Projeto

```text
finops-personal-agent/
├── .env.example                 # Template de variáveis de ambiente
├── .gitignore
├── docker-compose.yml           # Contêiner PostgreSQL 16 + pgvector
├── requirements.txt             # Dependências Python
├── README.md
├── docs/                        # Documentação de arquitetura, prompts, métricas e pitch
│   ├── 01-documentacao-agente.md
│   ├── 02-base-conhecimento.md
│   ├── 03-prompts.md
│   ├── 04-metricas.md
│   └── 05-pitch.md
├── sql/
│   └── init.sql                 # DDL relacional, tabela vetorial HNSW e indexadores
├── data/
│   ├── seed/                    # Carga inicial do perfil de demonstração (Lucas Mendes)
│   └── samples/                 # Amostras de texto/OCR para validação
└── src/
    ├── config.py                # Configurações centralizadas e variáveis de ambiente
    ├── app.py                   # Interface Streamlit e observabilidade
    ├── agents/                  # Roteador e agentes especialistas
    │   ├── llm_client.py        # Cliente HTTP Ollama com telemetria
    │   ├── router.py            # Classificador contextual de intenção
    │   ├── budget_agent.py      # Gestor de orçamento e extrator JSON
    │   └── investment_agent.py  # Educador financeiro com glossário ancorado
    ├── db/                      # Persistência e busca vetorial
    │   ├── connection.py        # Pool de conexões PostgreSQL + pgvector
    │   ├── repositories.py      # Repositórios SQL e seed automático
    │   └── vector_store.py      # Embeddings em lote e busca semântica HNSW
    └── pipelines/               # Coleta de dados e processamento de documentos
        ├── market_sync.py       # Sincronizador diário BCB + Tesouro + Open Finance
        └── document_ocr.py      # Extração de texto de PDF e imagens
```

---

## 🚀 Como Executar

### 1. Pré-requisitos
- **Docker** (para o banco `pgvector/pgvector:pg16`)
- **Python 3.11+**
- **Ollama** rodando localmente com os modelos:
  ```bash
  ollama pull qwen2.5:7b
  ollama pull nomic-embed-text
  ```

### 2. Subir o Banco de Dados
```bash
docker compose up -d
```

### 3. Configurar Ambiente Python
```bash
python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

### 4. Sincronizar Base de Mercado e Iniciar a Aplicação
```bash
python src/pipelines/market_sync.py
streamlit run src/app.py
```

---

## 📚 Documentação Detalhada
- [01 — Documentação do Agente](./docs/01-documentacao-agente.md)
- [02 — Base de Conhecimento](./docs/02-base-conhecimento.md)
- [03 — Prompts e Engenharia de Contexto](./docs/03-prompts.md)
- [04 — Avaliação e Métricas](./docs/04-metricas.md)
- [05 — Pitch do Projeto](./docs/05-pitch.md)
