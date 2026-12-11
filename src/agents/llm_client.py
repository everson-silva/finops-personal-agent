import time
import requests
from config import LLM_MODEL, OLLAMA_GENERATE_URL


def executar_llm(
    prompt: str, temperature: float = 0.15, num_ctx: int = 4096
) -> tuple[str, dict]:
  inicio = time.perf_counter()
  try:
    r = requests.post(
        OLLAMA_GENERATE_URL,
        json={
            "model": LLM_MODEL,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": temperature, "num_ctx": num_ctx},
        },
        timeout=90,
    )
    r.raise_for_status()
    dados = r.json()
    latencia = time.perf_counter() - inicio
    tokens_prompt = dados.get("prompt_eval_count") or int(len(prompt) / 4)
    tokens_resposta = dados.get("eval_count") or int(
        len(dados["response"]) / 4
    )
    return dados["response"], {
        "latencia": latencia,
        "tokens_prompt": tokens_prompt,
        "tokens_resposta": tokens_resposta,
        "tokens_total": tokens_prompt + tokens_resposta,
    }
  except requests.exceptions.RequestException as e:
    return (
        f"Erro ao conectar no Ollama ({LLM_MODEL}): {e}",
        {
            "latencia": 0.0,
            "tokens_prompt": 0,
            "tokens_resposta": 0,
            "tokens_total": 0,
        },
    )
