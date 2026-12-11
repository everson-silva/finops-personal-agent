import os
from pathlib import Path
from dotenv import load_dotenv

# Diretórios base do projeto
SRC_DIR = Path(__file__).resolve().parent
BASE_DIR = SRC_DIR.parent
DATA_DIR = BASE_DIR / "data"
SEED_DIR = DATA_DIR / "seed"
SAMPLES_DIR = DATA_DIR / "samples"

load_dotenv(BASE_DIR / ".env")

# Banco de dados PostgreSQL + pgvector
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://lume_user:lume_password@localhost:5432/lume_tally",
)

# Servidor Ollama Local
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_GENERATE_URL = f"{OLLAMA_BASE_URL}/api/generate"
OLLAMA_EMBED_URL = f"{OLLAMA_BASE_URL}/api/embed"
OLLAMA_LEGACY_EMBED_URL = f"{OLLAMA_BASE_URL}/api/embeddings"

LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:7b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
