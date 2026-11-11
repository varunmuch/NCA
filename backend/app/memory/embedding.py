"""
The embedder interface the memory store depends on, plus a deterministic stand-in.

`CIE_EMBEDDER` selects the implementation: `hash` (tests, default when unset under pytest)
or `granite-r2-small` (IBM Granite Embedding English R2 small, run locally on CPU, offline).
To add another model (for example EmbeddingGemma), write a class with `model`, `dim` and
`embed`, and register it in `_FACTORIES`. `model` is stored on every row, because vectors
from different models are not comparable and the search functions ignore rows from any
other model. `CIE_EMBEDDING_DIM` must equal the database column; a mismatch fails loudly.
"""

import asyncio
import hashlib
import logging
import math
import os
import re
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

DEFAULT_EMBEDDER = "granite-r2-small"
MODELS_DIR = Path(__file__).resolve().parents[2] / "models"
GRANITE_HF_ID = "ibm-granite/granite-embedding-small-english-r2"
GRANITE_DIRNAME = "granite-embedding-small-english-r2"


class EmbedderConfigError(RuntimeError):
    """The embedder is misconfigured (unknown name, missing files, wrong dimension)."""

_WORD = re.compile(r"[a-z0-9']+")
_STOP = frozenset("a an and are as at be but by for from has have i if in is it its my of on or so that the this to was we what when which who will with you your me do does did can could should would about into".split())


class Embedder(Protocol):
    model: str
    dim: int

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    """
    Feature-hashing embedder for tests and local development. Texts that share
    meaningful words get similar vectors; it knows nothing about synonyms, so it is
    not a stand-in for a real model's quality, only for its plumbing.
    """

    model = "hash-v1"

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        words = [w for w in _WORD.findall(text.lower()) if w not in _STOP]
        vec = [0.0] * self.dim
        for token in [*words, *(f"{a}_{b}" for a, b in zip(words, words[1:], strict=False))]:
            digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            vec[index] += 1.0 if digest[4] % 2 == 0 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]


class GraniteEmbedder:
    """
    IBM Granite Embedding English R2 small (47M parameters, 384 dimensions, Apache 2.0),
    via sentence-transformers on CPU. Loaded lazily, offline, from backend/models/. The
    forward pass runs in a worker thread so it never blocks the event loop.
    """

    model = "granite-embedding-small-english-r2"
    dim = 384
    batch_size = 16
    max_chars = 8000  # ~2k tokens; chunks are short, this only guards pathological input

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else MODELS_DIR / GRANITE_DIRNAME
        self._st = None
        self._lock = asyncio.Lock()

    def _load(self):
        if self._st is None:
            if not (self.path / "modules.json").exists():
                raise EmbedderConfigError(
                    f"Embedding model files not found at {self.path}. "
                    "Run: python -m scripts.download_embedder"
                )
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            from sentence_transformers import SentenceTransformer

            st = SentenceTransformer(str(self.path), device="cpu", local_files_only=True,
                                     model_kwargs={"dtype": "float32"})
            actual = st.get_embedding_dimension()
            if actual != self.dim:
                raise EmbedderConfigError(f"Embedding model has {actual} dimensions, expected {self.dim}.")
            self._st = st
        return self._st

    def _encode(self, texts: list[str]) -> list[list[float]]:
        st = self._load()
        out = st.encode([t[: self.max_chars] for t in texts], batch_size=self.batch_size,
                        normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        return [[float(x) for x in row] for row in out]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return await asyncio.to_thread(self._encode, texts)


_FACTORIES = {
    "hash": lambda dim: HashEmbedder(dim),
    "granite-r2-small": lambda dim: GraniteEmbedder(),
}

_cached: dict[str, Embedder] = {}


def embedding_dim() -> int:
    return int(os.getenv("CIE_EMBEDDING_DIM", "384"))


def get_embedder() -> Embedder:
    """The configured embedder (cached). Raises EmbedderConfigError on a bad configuration."""
    name = os.getenv("CIE_EMBEDDER", DEFAULT_EMBEDDER).strip().lower()
    factory = _FACTORIES.get(name)
    if factory is None:
        raise EmbedderConfigError(f"CIE_EMBEDDER={name!r} is not one of: {', '.join(sorted(_FACTORIES))}.")
    dim = embedding_dim()
    key = f"{name}:{dim}"
    if key not in _cached:
        embedder = factory(dim)
        if embedder.dim != dim:
            raise EmbedderConfigError(
                f"CIE_EMBEDDING_DIM={dim} but {embedder.model} produces {embedder.dim} dimensions. "
                "The database column is fixed at migration time; they must match."
            )
        _cached[key] = embedder
    return _cached[key]


def reset_embedder() -> None:
    """For tests."""
    _cached.clear()
