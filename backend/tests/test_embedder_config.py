"""CIE_EMBEDDER picks the embedder; CIE_EMBEDDING_DIM must match the database column; the model name on rows is stable."""

import asyncio

import pytest

from app.memory import embedding
from app.memory.embedding import EmbedderConfigError, GraniteEmbedder, HashEmbedder, get_embedder, reset_embedder


@pytest.fixture(autouse=True)
def fresh():
    reset_embedder()
    yield
    reset_embedder()


def test_hash_is_selected_in_tests(monkeypatch):
    monkeypatch.setenv("CIE_EMBEDDER", "hash")
    assert isinstance(get_embedder(), HashEmbedder) and get_embedder().model == "hash-v1"


def test_granite_is_the_default_and_names_itself_specifically(monkeypatch):
    monkeypatch.delenv("CIE_EMBEDDER", raising=False)
    embedder = get_embedder()  # constructing does not load the model
    assert isinstance(embedder, GraniteEmbedder)
    assert (embedder.model, embedder.dim) == ("granite-embedding-small-english-r2", 384)
    assert embedding.GRANITE_HF_ID == "ibm-granite/granite-embedding-small-english-r2"


def test_unknown_name_fails_clearly(monkeypatch):
    monkeypatch.setenv("CIE_EMBEDDER", "nope")
    with pytest.raises(EmbedderConfigError, match="CIE_EMBEDDER"):
        get_embedder()


def test_dimension_mismatch_fails_clearly(monkeypatch):
    monkeypatch.setenv("CIE_EMBEDDER", "granite-r2-small")
    monkeypatch.setenv("CIE_EMBEDDING_DIM", "768")
    with pytest.raises(EmbedderConfigError, match="CIE_EMBEDDING_DIM=768"):
        get_embedder()


def test_missing_model_files_say_how_to_download(tmp_path):
    with pytest.raises(EmbedderConfigError, match="download_embedder"):
        asyncio.run(GraniteEmbedder(tmp_path).embed(["hello"]))
