"""Download real model assets into the project's ignored models directory."""

import os
from pathlib import Path

os.environ.setdefault("HF_HOME", str(Path("models/huggingface").resolve()))
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("INDRA_OCR_MODEL_DIR", str(Path("models/indra").resolve()))

from huggingface_hub import hf_hub_download, snapshot_download

if __name__ == "__main__":
    snapshot_download(
        "datalab-to/indra-ocr", revision="7b8dfd312a0da369f097a2a06972a7c3795c9236", local_dir="models/indra"
    )
    print("Indra downloaded", flush=True)
    from app.search import models

    models()
    print("Embedding and reranking models downloaded", flush=True)
    hf_hub_download(
        "bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF",
        revision="ae44f08e1392f39c0e474af10c3ff8355c8b6688",
        filename="Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        local_dir="models",
    )
    print("All models ready", flush=True)
