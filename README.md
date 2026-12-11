# 💡 Lume Tally — Assistente Financeiro Multi-Agente (Local-First)

Assistente inteligente de organização financeira pessoal e educação sobre investimentos construído com arquitetura **Multi-Agente**, **PostgreSQL 16 + `pgvector`**, **Ollama (`qwen2.5:7b` + `nomic-embed-text`)** e **Streamlit**, integrado às APIs públicas do **Banco Central do Brasil (BCB)**, **Tesouro Direto** e **Open Finance Brasil**.

---

## 🏗️ Arquitetura do Sistema

```mermaid
flowchart TD
    U[Usuário] -->|Chat / Múltiplos PDFs / Imagens| UI[Streamlit UI - src/app.py]
    UI -->|Extração JSON + Fallback Regex| EXT[Extrator de Lançamentos]
    UI -->|OCR / PDF| OCR[src/pipelines/document_ocr.py]
    EXT --> PG[(PostgreSQL 16 + pgvector)]
    OCR --> PG

    ETL[src/pipelines/market_sync.py] -->|Selic, CDI, IPCA| BCB[API Banco Central]
    ETL -->|Títulos Públicos| TD[Tesouro Direto]
    ETL -->|CDB, LCI, LCA, CRI, CRA| OF[Open Finance Brasil]
    ETL -->|Embeddings em Lote| PG

    UI --> RTR[Agente Roteador Híbrido]
    RTR -->|ORCAMENTO| AG1[Gestor de Orçamento - SQL First]
    RTR -->|INVESTIMENTOS| AG2[Educador de Investimentos - RAG + Simulador]
    RTR -->|FORA_ESCOPO| GRD[Guardrail de Escopo]

    PG <--> AG1
    PG <--> AG2
```

### Principais Recursos e Decisões Técnicas
- **Privacidade Total (Local-First):** Toda a inferência LLM (`qwen2.5:7b`) e geração de embeddings (`nomic-embed-text`, 768 dimensões) ocorre localmente via Ollama, garantindo conformidade com a LGPD para documentos bancários sensíveis.
- **Arquitetura Multi-Agente com Roteador Híbrido (`router.py`):** Combina regras léxicas determinísticas de alta precisão com classificação contextual via LLM (`temperature=0.0`) para direcionar consultas entre Orçamento, Educação sobre Investimentos e Guardrail de escopo.
- **Isolamento de Contexto & Precisão Matemática (`budget_agent.py`):**
  - *Modo Resumo (SQL-First):* Injeta apenas agregados pré-calculados no PostgreSQL/Pandas (eliminando ruído e erros aritméticos de SLMs 7B).
  - *Modo Detalhado sob Demanda:* Carrega a listagem linha a linha e os chunks do `pgvector` apenas quando o usuário solicita o extrato detalhado.
- **Ingestão Multimodal Resiliente (`document_ocr.py`):** Suporta upload simultâneo de múltiplos PDFs e imagens (`pypdf` + `Tesseract OCR`), extraindo transações via JSON estruturado com **fallback determinístico por regex** e truncamento defensivo no banco.
- **Educação Financeira com Simulador Determinístico (`investment_agent.py`):** Sincroniza diariamente Selic, CDI, IPCA e ofertas do Tesouro Direto / Open Finance Brasil (com coleta paralela via `ThreadPoolExecutor` e catálogo de referência fallback), executando simulações comparativas de 12 meses (Bruto vs. Líquido após IR regressivo) em Python sob guardrails estritos de não recomendação de ativos.
- **Memória Consolidada e Observabilidade Local:** Persiste resumos de sessão na tabela `historico_interacoes` e exibe rota ativa, latência por turno e contagem de tokens em tempo real na interface.

---

## 📊 Métricas e Resultados Validados

| Cenário Avaliado | Latência | Tokens Totais (Prompt / Resp.) | Resultado Validado |
| :--- | :--- | :--- | :--- |
| **Ingestão de 4 PDFs Reais** *(Fatura + 3 Boletos)* | Batch ETL | JSON + Regex Fallback | **18 despesas** extraídas e gravadas no PostgreSQL totalizando **R$ 5.524,80** |
| **Resumo Orçamentário (Antes)** *(Linhas brutas + RAG)* | 13,78 s | 3.099 (2.050 / 1.049) | Contexto poluído com recalculo indevido pelo SLM |
| **Resumo Orçamentário (Depois)** *(Agregado SQL-First)* | **7,01 s (-49%)** | **1.204 (-61%)** (934 / 270) | **100% de exatidão:** Renda R$ 8.000,00, Despesas R$ 5.524,80, Saldo Livre R$ 2.475,20 |
| **Detalhamento de Extrato** *(18 itens sob demanda)* | 11,79 s | 2.887 (2.072 / 815) | Listagem completa agrupada nas 7 categorias sem duplicação |
| **Educador de Investimentos** *(RAG `pgvector` + Simulador)* | **5,16 s** | 4.087 (3.837 / 250) | Simulação líquida de 12 meses (CDB vs. LCI/LCA) com guardrail ativo |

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
│   ├── arquivos_exemplo/        # PDFs de demonstração (Fatura, Holerite, Boletos e Conta de Luz)
│   ├── seed/                    # Carga inicial do perfil de demonstração (Lucas Mendes)
│   └── samples/                 # Amostras de texto/OCR para validação unitária
└── src/
    ├── config.py                # Configurações centralizadas e variáveis de ambiente
    ├── app.py                   # Interface Streamlit, upload múltiplo e observabilidade
    ├── agents/                  # Roteador híbrido e agentes especialistas
    │   ├── llm_client.py        # Cliente HTTP Ollama com telemetria de tokens e latência
    │   ├── router.py            # Roteador híbrido (regras determinísticas + LLM contextual)
    │   ├── budget_agent.py      # Gestor de orçamento (Modo Resumo/Detalhado) e extrator multimodal
    │   └── investment_agent.py  # Educador financeiro com simulador determinístico e glossário
    ├── db/                      # Persistência relacional e busca vetorial
    │   ├── connection.py        # Pool de conexões PostgreSQL + pgvector
    │   ├── repositories.py      # Repositórios SQL com sanitização e seed automático
    │   └── vector_store.py      # Embeddings em lote (/api/embed) e busca semântica HNSW
    └── pipelines/               # Coleta de dados externos e processamento de documentos
        ├── market_sync.py       # Sincronizador paralelo BCB + Tesouro Direto + Open Finance
        └── document_ocr.py      # Extração de texto de PDF (pypdf) e imagens (Tesseract OCR)
```

---

## 🚀 Como Executar

### 1. Pré-requisitos
- **Docker** (para o banco `pgvector/pgvector:pg16`)
- **Python 3.11+**
- **Tesseract OCR** instalado no sistema operacional (com pacote de idioma `por` para leitura de imagens)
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