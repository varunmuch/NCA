"""
Chunk the public knowledge (careers, colleges, scholarships, programs) into knowledge_chunks, embed it,
and keep it current.

  python -m scripts.build_knowledge_index [--dry-run] [--corpus careers ...]

Every chunk carries source, url and as_of taken from the data file it came from. A section whose file
gives no date, or no source, is skipped and counted: nothing is invented (rule 11). The O*NET career
descriptions have no retrieval date in careers.json, so they are not indexed until the file has one.

Re-embeds only changed content: a chunk's content_hash covers its title and text, so a refresh that
changes only the source, url or date updates those fields and keeps the vector. A chunk whose embedding
came from a different model is re-embedded. Chunks no longer in the data files are removed.

Writes as the OWNER role (knowledge is read-only to the app role cie_app). The owner URL comes from
CIE_KNOWLEDGE_OWNER_URL, or CIE_TEST_OWNER_URL (set by `python3 harness/dev/dev_db.py exec`).
Public data only: no student data passes through here.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.memory.embedding import get_embedder
from app.memory.store import vec_literal

DATA = BACKEND / "app" / "data"
CORPORA = ("careers", "colleges", "scholarships", "programs")
BATCH = 32
PROGRAMS_PER_CHUNK = 10


@dataclass
class Chunk:
    corpus: str
    entity_id: str
    kind: str
    index: int
    title: str
    content: str
    source: str
    url: str | None
    as_of: date
    metadata: dict = field(default_factory=dict)

    @property
    def key(self) -> tuple:
        return (self.corpus, self.entity_id, self.kind, self.index)

    @property
    def content_hash(self) -> bytes:
        return hashlib.sha256(f"{self.title}\n{self.content}".encode()).digest()

    @property
    def provenance(self) -> tuple:
        return (self.source, self.url, self.as_of)


def _load(name: str) -> dict:
    return json.loads((DATA / name).read_text())


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _money(value) -> str:
    return f"${value:,.0f}"


# ------------------------------------------------------------------ builders

def career_chunks(skipped: list[str]) -> list[Chunk]:
    titles = {c["slug"]: c["title"] for c in _load("careers.json")["careers"]}
    data = _load("career_data.json")
    sources = data.get("sources", {})
    out: list[Chunk] = []

    def provenance(section: str) -> tuple[str, str | None, date] | None:
        info = sources.get(section) or {}
        as_of = _date(info.get("retrieved") or data.get("retrieved"))
        return (info["name"][:64], info.get("url"), as_of) if info.get("name") and as_of else None

    for slug, entry in data["careers"].items():
        title = titles.get(slug, slug)
        wages, outlook = entry.get("wages") or {}, entry.get("outlook") or {}
        lines = []

        for area, label in (("national", "United States"), ("florida", "Florida")):
            w = wages.get(area) or {}
            if w.get("annual_median"):
                lines.append(f"{label}: typical (median) pay is {_money(w['annual_median'])} a year" +
                             (f", from {_money(w['annual_p10'])} (lowest 10 percent) to {_money(w['annual_p90'])} (highest 10 percent)" if w.get("annual_p10") and w.get("annual_p90") else "") + ".")

        if outlook.get("growth_percent") is not None:
            lines.append(f"Jobs are expected to grow {outlook['growth_percent']} percent over {outlook.get('period', 'the decade')}" +
                         (f", with about {outlook['openings_per_year']:,} openings a year." if outlook.get("openings_per_year") else "."))

        p = provenance("wages")
        if lines and p:
            out.append(Chunk("careers", slug, "pay_outlook", 0, title, f"{title}. " + " ".join(lines), p[0], p[1], p[2]))
        elif lines:
            skipped.append(f"careers/{slug}/pay_outlook: no source or date")

        edu = entry.get("education") or {}
        p = provenance("education")
        if edu.get("typical_entry") and p:
            text = f"{title}. Typical entry-level education: {edu['typical_entry']}. Work experience usually needed: {edu.get('work_experience', 'unknown')}. On-the-job training: {edu.get('training', 'unknown')}."
            out.append(Chunk("careers", slug, "education", 0, title, text, p[0], p[1], p[2]))

        p = provenance("licenses")
        licenses = entry.get("licenses") or []
        if licenses and p:
            names = "; ".join(f"{lic['title']} ({lic.get('agency', 'state agency')})" for lic in licenses[:5] if lic.get("title"))
            out.append(Chunk("careers", slug, "licenses", 0, title, f"{title}. Florida licenses that can apply: {names}.", p[0], p[1], p[2]))

        p = provenance("ap_courses")
        ap = entry.get("ap_courses") or []
        if ap and p:
            out.append(Chunk("careers", slug, "ap_courses", 0, title, f"{title}. AP courses that fit this career: {', '.join(ap)}.", p[0], p[1], p[2]))

    skipped.append("careers/*/overview: careers.json has no retrieval date, so O*NET descriptions are not indexed")
    return out


def _colleges() -> tuple[dict, list[dict]]:
    doc = _load("florida_colleges.json")
    return doc["source"], doc["data"]


def college_chunks(skipped: list[str]) -> list[Chunk]:
    source, colleges = _colleges()
    as_of, adm_as_of = _date(source.get("retrieved")), _date(source.get("admissions_retrieved"))
    name = (source.get("name") or "")[:64]
    out: list[Chunk] = []

    if not (as_of and name):
        skipped.append("colleges: no source or date")
        return out

    for c in colleges:
        kind = f"{c.get('kind', '')} {c.get('ownership', '').lower()}".strip()
        facts = [f"{c['name']} is a {kind} college in {c.get('city', 'Florida')}, Florida."]
        if c.get("net_price") is not None:
            facts.append(f"Average net price per year: {_money(c['net_price'])}.")
        if c.get("graduation_rate") is not None:
            facts.append(f"Graduation rate: {c['graduation_rate']} percent.")
        if c.get("students"):
            facts.append(f"About {c['students']:,} students.")
        out.append(Chunk("colleges", c["id"], "overview", 0, c["name"], " ".join(facts), name, c.get("url") or source.get("url"), as_of))

        adm = c.get("admissions") or {}
        parts = []
        if adm.get("admit_rate") is not None:
            parts.append(f"Admit rate: {adm['admit_rate']} percent.")
        if adm.get("sat_25") and adm.get("sat_75"):
            parts.append(f"Middle half of SAT scores: {adm['sat_25']} to {adm['sat_75']}.")
        if adm.get("act_25") and adm.get("act_75"):
            parts.append(f"Middle half of ACT scores: {adm['act_25']} to {adm['act_75']}.")
        if adm.get("test_policy"):
            parts.append(f"Test policy: {adm['test_policy']}.")
        if parts and adm_as_of:
            out.append(Chunk("colleges", c["id"], "admissions", 0, c["name"], f"{c['name']} admissions. " + " ".join(parts), name, c.get("url") or source.get("url"), adm_as_of))
        elif parts:
            skipped.append(f"colleges/{c['id']}/admissions: no date")

    return out


def program_chunks(skipped: list[str]) -> list[Chunk]:
    source, colleges = _colleges()
    as_of, name = _date(source.get("retrieved")), (source.get("name") or "")[:64]
    out: list[Chunk] = []

    if not (as_of and name):
        skipped.append("programs: no source or date")
        return out

    for c in colleges:
        lines = []
        for programs in (c.get("programs") or {}).values():
            for p in programs:
                line = f"{p['title']} ({p.get('credential', 'program')})"
                if p.get("earnings_median"):
                    line += f", median earnings about {_money(p['earnings_median'])} a year, {p.get('earnings_years') or 'a few'} years after finishing"
                lines.append(line)

        for i in range(0, len(lines), PROGRAMS_PER_CHUNK):
            body = f"{c['name']} offers these programs: " + "; ".join(lines[i:i + PROGRAMS_PER_CHUNK]) + "."
            out.append(Chunk("programs", c["id"], "programs", i // PROGRAMS_PER_CHUNK, c["name"], body, name, c.get("url") or source.get("url"), as_of))

    return out


def scholarship_chunks(skipped: list[str]) -> list[Chunk]:
    doc = _load("college_scholarships.json")
    as_of = _date(doc.get("retrieved"))
    names = {c["id"]: c["name"] for c in _colleges()[1]}
    out: list[Chunk] = []

    if not as_of:
        skipped.append("scholarships: no date")
        return out

    for key, state in (doc.get("state") or {}).items():
        url = state.get("source_url") or state.get("url")
        levels = "; ".join(
            f"{lv['name']}: weighted GPA {lv['weighted_gpa']}, SAT {lv['sat']} or ACT {lv['act']}, {lv['volunteer_hours']} volunteer hours or {lv['paid_hours']} paid hours"
            for lv in state.get("levels", []))
        body = f"{state['name']}. " + " ".join(state.get("common", [])) + (f" Levels: {levels}." if levels else "") + (f" {state['hours_rule']}" if state.get("hours_rule") else "") + (f" {state['changes']}" if state.get("changes") else "")
        if url and state.get("source"):
            out.append(Chunk("scholarships", key, "eligibility", 0, state["name"], body, "Florida Dept. of Education, OSFA", url, as_of))
        else:
            skipped.append(f"scholarships/{key}: no source or url")

    for cid, entry in (doc.get("colleges") or {}).items():
        college = names.get(cid, cid)
        awards = " ".join(f"{a['name']}: {a.get('for', '')}" for a in entry.get("awards", []))
        body = f"Scholarships at {college}. {entry.get('how', '')} {awards}".strip()
        if entry.get("page"):
            out.append(Chunk("scholarships", cid, "awards", 0, f"{college} scholarships", body, f"{college} financial aid"[:64], entry["page"], as_of))
        else:
            skipped.append(f"scholarships/{cid}: no url")

    return out


BUILDERS = {"careers": career_chunks, "colleges": college_chunks, "scholarships": scholarship_chunks, "programs": program_chunks}


def build_chunks(corpora=CORPORA) -> tuple[list[Chunk], list[str]]:
    skipped: list[str] = []
    chunks: list[Chunk] = []

    for corpus in corpora:
        chunks.extend(BUILDERS[corpus](skipped))

    return chunks, skipped


# ------------------------------------------------------------------ database

class PgRepo:
    """knowledge_chunks as the owner role."""

    def __init__(self, url: str) -> None:
        from sqlalchemy.ext.asyncio import create_async_engine

        self.engine = create_async_engine(url)

    async def existing(self, corpora) -> dict:
        from sqlalchemy import text

        async with self.engine.connect() as conn:
            rows = (await conn.execute(text("""
                SELECT corpus, entity_id, chunk_kind, chunk_index, content_hash, embedding_model, embedding IS NOT NULL, source, url, as_of
                FROM knowledge_chunks WHERE corpus = ANY(:c)"""), {"c": list(corpora)})).all()
        return {tuple(r[:4]): {"hash": bytes(r[4]), "model": r[5], "has_vec": r[6], "provenance": (r[7], r[8], r[9])} for r in rows}

    async def upsert(self, chunk: Chunk, vector, model: str | None) -> None:
        from sqlalchemy import text

        async with self.engine.begin() as conn:
            await conn.execute(text("""
                INSERT INTO knowledge_chunks (corpus, entity_id, chunk_kind, chunk_index, title, content, content_hash,
                                              embedding, embedding_model, source, url, as_of, metadata)
                VALUES (:corpus, :eid, :kind, :idx, :title, :content, :h, CAST(:v AS vector), :m, :source, :url, :as_of, CAST(:meta AS jsonb))
                ON CONFLICT (corpus, entity_id, chunk_kind, chunk_index) DO UPDATE SET
                    title = EXCLUDED.title, content = EXCLUDED.content, content_hash = EXCLUDED.content_hash,
                    embedding = EXCLUDED.embedding, embedding_model = EXCLUDED.embedding_model,
                    source = EXCLUDED.source, url = EXCLUDED.url, as_of = EXCLUDED.as_of, metadata = EXCLUDED.metadata, updated_at = now()"""),
                {"corpus": chunk.corpus, "eid": chunk.entity_id, "kind": chunk.kind, "idx": chunk.index, "title": chunk.title,
                 "content": chunk.content, "h": chunk.content_hash, "v": vec_literal(vector), "m": model if vector is not None else None,
                 "source": chunk.source, "url": chunk.url, "as_of": chunk.as_of, "meta": json.dumps(chunk.metadata)})

    async def touch(self, chunk: Chunk) -> None:
        """Source, url or date changed but the text did not: keep the vector."""
        from sqlalchemy import text

        async with self.engine.begin() as conn:
            await conn.execute(text("""
                UPDATE knowledge_chunks SET source = :source, url = :url, as_of = :as_of, updated_at = now()
                WHERE corpus = :corpus AND entity_id = :eid AND chunk_kind = :kind AND chunk_index = :idx"""),
                {"source": chunk.source, "url": chunk.url, "as_of": chunk.as_of, "corpus": chunk.corpus, "eid": chunk.entity_id, "kind": chunk.kind, "idx": chunk.index})

    async def remove(self, keys) -> None:
        from sqlalchemy import text

        async with self.engine.begin() as conn:
            for corpus, eid, kind, idx in keys:
                await conn.execute(text("DELETE FROM knowledge_chunks WHERE corpus = :c AND entity_id = :e AND chunk_kind = :k AND chunk_index = :i"),
                                   {"c": corpus, "e": eid, "k": kind, "i": idx})

    async def close(self) -> None:
        await self.engine.dispose()


async def reindex(chunks: list[Chunk], repo, embedder, *, corpora=CORPORA, dry_run: bool = False) -> dict:
    """Bring knowledge_chunks in line with `chunks`. Embeds only new or changed text."""
    existing = await repo.existing(corpora)
    counts = {"chunks": len(chunks), "new": 0, "changed": 0, "unchanged": 0, "provenance_updated": 0, "removed": 0, "embed_failed": 0}
    to_embed: list[Chunk] = []

    for chunk in chunks:
        old = existing.get(chunk.key)

        if old is None:
            counts["new"] += 1
            to_embed.append(chunk)
        elif old["hash"] != chunk.content_hash or old["model"] != embedder.model or not old["has_vec"]:
            counts["changed"] += 1
            to_embed.append(chunk)
        elif old["provenance"] != chunk.provenance:
            counts["provenance_updated"] += 1
            if not dry_run:
                await repo.touch(chunk)
        else:
            counts["unchanged"] += 1

    current = {c.key for c in chunks}
    stale = [k for k in existing if k not in current]
    counts["removed"] = len(stale)

    if dry_run:
        return counts

    for i in range(0, len(to_embed), BATCH):
        batch = to_embed[i:i + BATCH]

        try:
            vectors = await embedder.embed([f"{c.title}. {c.content}" for c in batch])
        except Exception as exc:  # still store the text: keyword search works until the next run embeds it  # noqa: BLE001
            print(f"embedding failed for {len(batch)} chunks: {type(exc).__name__}")
            vectors = [None] * len(batch)
            counts["embed_failed"] += len(batch)

        for chunk, vector in zip(batch, vectors, strict=True):
            await repo.upsert(chunk, vector, embedder.model)

    if stale:
        await repo.remove(stale)

    return counts


def owner_url() -> str | None:
    url = os.getenv("CIE_KNOWLEDGE_OWNER_URL") or os.getenv("CIE_TEST_OWNER_URL")
    return url.replace("postgresql://", "postgresql+asyncpg://", 1) if url else None


async def run(corpora=CORPORA, *, dry_run: bool = False, repo=None, embedder=None) -> dict:
    chunks, skipped = build_chunks(corpora)

    if repo is None:
        url = owner_url()
        if not url:
            raise SystemExit("No owner database URL. Set CIE_KNOWLEDGE_OWNER_URL (or use: python3 harness/dev/dev_db.py exec ...).")
        repo = PgRepo(url)

    try:
        counts = await reindex(chunks, repo, embedder or get_embedder(), corpora=corpora, dry_run=dry_run)
    finally:
        if hasattr(repo, "close"):
            await repo.close()

    counts["skipped"] = len(skipped)

    for line in skipped:
        print("skipped:", line)

    return counts


def reindex_after_refresh() -> None:
    """Called at the end of refresh_career_data. Never fails the refresh: it says what to do instead."""
    if not owner_url():
        print("\nKnowledge index not rebuilt (no owner database URL). Run: python -m scripts.build_knowledge_index")
        return

    try:
        print("\nKnowledge index:", asyncio.run(run(("careers",))))
    except Exception as exc:  # noqa: BLE001
        print(f"\nKnowledge index not rebuilt ({type(exc).__name__}). Run: python -m scripts.build_knowledge_index")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--corpus", nargs="+", choices=CORPORA, default=list(CORPORA))
    args = parser.parse_args()
    print(asyncio.run(run(tuple(args.corpus), dry_run=args.dry_run)))


if __name__ == "__main__":
    main()
