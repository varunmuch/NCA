"""The bridge secret must be long and not a placeholder; the error names the variable, never the value."""

import pytest

from app.core.config import check_bridge_secret

GOOD = "k3j9-Xv2mQ8rTz1LpW5nB7yHd4sFgA6e"


def test_good_secret_passes(monkeypatch):
    monkeypatch.setenv("CIE_AUTH_BRIDGE_SECRET", GOOD)
    check_bridge_secret()
    check_bridge_secret("dev-bridge-secret-local-only-0123456789abcdef")


@pytest.mark.parametrize(
    "value",
    ["", "   ", "short", "x" * 31, "change-me", "CHANGEME", "secret", "placeholder", "test", "example", "a" * 40],
)
def test_bad_secrets_are_refused(value):
    with pytest.raises(RuntimeError) as error:
        check_bridge_secret(value)

    assert "CIE_AUTH_BRIDGE_SECRET" in str(error.value)

    if len(value.strip()) > 12:
        assert value not in str(error.value)


def test_missing_env_is_refused(monkeypatch):
    monkeypatch.delenv("CIE_AUTH_BRIDGE_SECRET", raising=False)

    with pytest.raises(RuntimeError, match="CIE_AUTH_BRIDGE_SECRET"):
        check_bridge_secret()


def test_dev_tool_and_ci_defaults_are_valid():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    default = re.search(r'"CIE_AUTH_BRIDGE_SECRET", "([^"]+)"', (root / "harness/dev/dev_db.py").read_text()).group(1)
    check_bridge_secret(default)

    for value in re.findall(r"CIE_AUTH_BRIDGE_SECRET: (\S+)", (root / ".github/workflows/ci.yml").read_text()):
        check_bridge_secret(value)
