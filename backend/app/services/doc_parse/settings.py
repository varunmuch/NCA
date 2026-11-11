"""
Where the local document parser keeps its models, and the offline switches.

Docling's layout and table models are downloaded ONCE ahead of time
(`python -m app.services.doc_parse.download_models`). After that the parser
runs with no network at all.
"""

import os
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[3]

# Override with DOC_PARSE_MODELS_DIR in the environment.
DEFAULT_MODELS_DIR = BACKEND_ROOT / "models" / "docling"

# Tesseract is the pinned OCR engine: the system binary, English only.
TESSERACT_CMD = os.environ.get("DOC_PARSE_TESSERACT_CMD", "/usr/bin/tesseract")
TESSERACT_LANGS = ["eng"]


def models_dir() -> Path:
    return Path(os.environ.get("DOC_PARSE_MODELS_DIR") or DEFAULT_MODELS_DIR)


def force_offline() -> None:
    """
    Make the Hugging Face and transformers libraries refuse the network.

    This sets environment variables for the WHOLE process, not just the
    parser. That is intended: document text must never leave the machine, and
    nothing else in the backend uses the Hugging Face hub at runtime.
    """

    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["DO_NOT_TRACK"] = "1"
