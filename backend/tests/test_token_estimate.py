"""estimate_tokens reads characters per token from the active model profile."""

from app.core import llm


def _use(monkeypatch, tmp_path, profile_text, name="p"):
    monkeypatch.setattr(llm, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(llm, "_chars_per_token", None)

    if profile_text is not None:
        (tmp_path / f"{name}.yaml").write_text(profile_text)

    monkeypatch.setenv("CIE_MODEL_PROFILE", name)


def test_no_profile_uses_conservative_default(monkeypatch):
    monkeypatch.delenv("CIE_MODEL_PROFILE", raising=False)
    monkeypatch.setattr(llm, "_chars_per_token", None)
    assert llm.estimate_tokens("a" * 300) == 100


def test_profile_value_is_used_and_cached(monkeypatch, tmp_path):
    _use(monkeypatch, tmp_path, "chars_per_token: 4.0\n")
    assert llm.estimate_tokens("a" * 400) == 100
    (tmp_path / "p.yaml").write_text("chars_per_token: 2.0\n")
    assert llm.estimate_tokens("a" * 400) == 100  # cached


def test_null_or_missing_profile_falls_back(monkeypatch, tmp_path):
    _use(monkeypatch, tmp_path, "chars_per_token: null\n")
    assert llm.load_chars_per_token() == llm.DEFAULT_CHARS_PER_TOKEN
    _use(monkeypatch, tmp_path, None, name="absent")
    assert llm.load_chars_per_token() == llm.DEFAULT_CHARS_PER_TOKEN


def test_absurd_value_is_capped(monkeypatch, tmp_path):
    _use(monkeypatch, tmp_path, "chars_per_token: 40\n")
    assert llm.load_chars_per_token() == llm.MAX_CHARS_PER_TOKEN


def test_profile_name_cannot_escape_the_folder(monkeypatch, tmp_path):
    _use(monkeypatch, tmp_path, None, name="../evil")
    assert llm.load_chars_per_token() == llm.DEFAULT_CHARS_PER_TOKEN
