"""
One-time download of the embedding model into backend/models/ (gitignored).

At runtime the app loads it offline from that folder; nothing is fetched while serving.
Only the public model files are downloaded; no student data is involved.

Usage (from backend/):  .venv/bin/python -m scripts.download_embedder
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.memory.embedding import GRANITE_DIRNAME, GRANITE_HF_ID, MODELS_DIR  # noqa: E402


def main() -> None:
    from huggingface_hub import snapshot_download

    target = MODELS_DIR / GRANITE_DIRNAME
    snapshot_download(GRANITE_HF_ID, local_dir=str(target),
                      allow_patterns=["*.json", "*.safetensors", "1_Pooling/*", "README.md", "LICENSE*"])
    print(f"Downloaded {GRANITE_HF_ID} to {target}")


if __name__ == "__main__":
    main()
