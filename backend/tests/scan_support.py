"""Shared helpers: synthetic scans (made once per test run) and a parse cache."""

import json
from pathlib import Path

import pytest

from app.services.doc_parse import engine

needs_models = pytest.mark.skipif(
    not engine.models_available(),
    reason="Docling models are not downloaded: run python -m app.services.doc_parse.download_models",
)

_cache: dict = {}
_dir: list = []


def scan_dir(base: Path) -> Path:
    if not _dir:
        from scripts.make_scan_fixtures import make_fixtures

        out = base / "scans"
        make_fixtures(out)
        _dir.append(out)

    return _dir[0]


def truth_for(path: Path) -> dict:
    return json.loads(path.with_suffix(".json").read_text())


def parse_cached(path: Path):
    if path not in _cache:
        _cache[path] = engine.parse_file(path)

    return _cache[path]
