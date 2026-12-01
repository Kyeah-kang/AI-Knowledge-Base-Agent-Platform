"""Download the configured reranker into the approved E: cache directory."""

import os
from pathlib import Path

from app.core.config import settings


def main() -> None:
    cache = Path(settings.RERANK_CACHE_DIR)
    cache.mkdir(parents=True, exist_ok=True)
    hf_cache = cache / "huggingface"
    hf_cache.mkdir(parents=True, exist_ok=True)
    # The host may already export HF_HOME pointing to another drive. Override it
    # here so this explicit download command always honors the project policy.
    os.environ["HF_HOME"] = str(hf_cache)
    os.environ["HF_HUB_CACHE"] = str(hf_cache / "hub")
    os.environ["SENTENCE_TRANSFORMERS_HOME"] = str(cache)
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    from sentence_transformers import CrossEncoder

    CrossEncoder(settings.RERANK_MODEL_NAME, cache_folder=str(cache))
    print(f"Reranker cached at {cache}")


if __name__ == "__main__":
    main()
