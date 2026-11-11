"""Knowledge index: provenance on every chunk, nothing invented, re-embeds only changed content."""

import asyncio
from datetime import date

from app.memory.embedding import HashEmbedder
from scripts import build_knowledge_index as ki


def run(coro):
    return asyncio.run(coro)


class FakeRepo:
    def __init__(self):
        self.rows = {}
        self.touched = []

    async def existing(self, corpora):
        return {k: dict(v) for k, v in self.rows.items() if k[0] in corpora}

    async def upsert(self, chunk, vector, model):
        self.rows[chunk.key] = {"hash": chunk.content_hash, "model": model, "has_vec": vector is not None, "provenance": chunk.provenance}

    async def touch(self, chunk):
        self.touched.append(chunk.key)
        self.rows[chunk.key]["provenance"] = chunk.provenance

    async def remove(self, keys):
        for k in keys:
            self.rows.pop(k)


class CountingEmbedder(HashEmbedder):
    def __init__(self):
        super().__init__()
        self.embedded = 0

    async def embed(self, texts):
        self.embedded += len(texts)
        return await super().embed(texts)


def chunk(text="Pay is $50,000.", **kw):
    base = {"corpus": "careers", "entity_id": "nurse", "kind": "pay_outlook", "index": 0, "title": "Nurse", "content": text, "source": "BLS", "url": "https://www.bls.gov/", "as_of": date(2026, 10, 21)}
    return ki.Chunk(**{**base, **kw})


def test_every_real_chunk_has_source_and_date():
    chunks, skipped = ki.build_chunks()

    assert chunks and {c.corpus for c in chunks} == set(ki.CORPORA)
    assert all(c.source and isinstance(c.as_of, date) and c.content.strip() for c in chunks)
    assert all(c.url is None or c.url.startswith("http") or "." in c.url for c in chunks)
    assert len({c.key for c in chunks}) == len(chunks)
    assert any("no retrieval date" in s for s in skipped)  # O*NET descriptions are skipped, not given an invented date


def test_a_section_with_no_date_is_skipped_not_invented(monkeypatch):
    real = ki._load

    def no_dates(name):
        doc = real(name)
        if name == "career_data.json":
            doc["retrieved"] = None
            for s in doc["sources"].values():
                s.pop("retrieved", None)
        return doc

    monkeypatch.setattr(ki, "_load", no_dates)
    skipped: list[str] = []

    assert ki.career_chunks(skipped) == []


def test_second_run_embeds_nothing():
    repo, emb = FakeRepo(), CountingEmbedder()
    chunks = [chunk(), chunk(entity_id="chef", title="Chef")]

    first = run(ki.reindex(chunks, repo, emb))
    embedded = emb.embedded
    second = run(ki.reindex(chunks, repo, emb))

    assert first["new"] == 2 and second["unchanged"] == 2 and emb.embedded == embedded


def test_only_changed_text_is_re_embedded():
    repo, emb = FakeRepo(), CountingEmbedder()
    run(ki.reindex([chunk(), chunk(entity_id="chef", title="Chef")], repo, emb))
    emb.embedded = 0

    out = run(ki.reindex([chunk("Pay is $60,000."), chunk(entity_id="chef", title="Chef")], repo, emb))

    assert out["changed"] == 1 and out["unchanged"] == 1 and emb.embedded == 1


def test_new_date_with_same_text_keeps_the_vector():
    repo, emb = FakeRepo(), CountingEmbedder()
    run(ki.reindex([chunk()], repo, emb))
    emb.embedded = 0

    out = run(ki.reindex([chunk(as_of=date(2027, 1, 5))], repo, emb))

    assert out["provenance_updated"] == 1 and emb.embedded == 0 and repo.touched


def test_chunks_from_another_model_are_re_embedded():
    repo, emb = FakeRepo(), CountingEmbedder()
    run(ki.reindex([chunk()], repo, emb))
    key = chunk().key
    repo.rows[key]["model"] = "some-older-model"

    assert run(ki.reindex([chunk()], repo, emb))["changed"] == 1


def test_removed_entries_are_dropped_and_dry_run_writes_nothing():
    repo, emb = FakeRepo(), CountingEmbedder()
    run(ki.reindex([chunk(), chunk(entity_id="chef", title="Chef")], repo, emb))

    dry = run(ki.reindex([chunk()], repo, emb, dry_run=True))
    assert dry["removed"] == 1 and len(repo.rows) == 2

    run(ki.reindex([chunk()], repo, emb))
    assert list(repo.rows) == [chunk().key]


def test_embedder_failure_keeps_text_searchable():
    class Down(HashEmbedder):
        async def embed(self, texts):
            raise ConnectionError("down")

    repo = FakeRepo()
    out = run(ki.reindex([chunk()], repo, Down()))

    assert out["embed_failed"] == 1 and repo.rows[chunk().key]["has_vec"] is False


def test_refresh_ends_with_a_reindex():
    from pathlib import Path

    source = (Path(ki.__file__).parent / "refresh_career_data.py").read_text()

    assert source.index("reindex_after_refresh()") > source.index("OUTPUT.write_text")
