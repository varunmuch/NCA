import os
from pathlib import Path

import yaml
from dotenv import load_dotenv


BACKEND_ROOT = Path(__file__).resolve().parents[2]

ENV_PATH = BACKEND_ROOT / ".env"

CONFIG_PATH = (
    BACKEND_ROOT
    / "config"
    / "model_config.yaml"
)


load_dotenv(ENV_PATH)


def load_config() -> dict:
    with open(
        CONFIG_PATH,
        "r",
        encoding="utf-8",
    ) as file:
        return yaml.safe_load(file)


config = load_config()


def get_required_env(name: str) -> str:
    value = os.getenv(name)

    if not value:
        raise RuntimeError(
            f"Required environment variable "
            f"'{name}' is not configured."
        )

    return value


def get_optional_env(
    name: str,
    default: str = "",
) -> str:
    return os.getenv(
        name,
        default,
    )


def get_allowed_origins() -> list[str]:
    raw_value = os.getenv(
        "CIE_ALLOWED_ORIGINS",
        "",
    )

    origins = [
        item.strip()
        for item in raw_value.split(",")
        if item.strip()
    ]

    return origins


_PLACEHOLDER_SECRETS = {"change-me", "changeme", "secret", "placeholder", "test", "example", "dev-only", "password"}
MIN_SECRET_LENGTH = 32


def check_bridge_secret(value: str | None = None) -> None:
    """Refuse to start with a missing, short or placeholder bridge secret. Names the variable, never prints the value."""

    name = "CIE_AUTH_BRIDGE_SECRET"
    secret = os.getenv(name, "") if value is None else value
    cleaned = secret.strip().lower()

    if (
        not cleaned
        or len(secret.strip()) < MIN_SECRET_LENGTH
        or cleaned in _PLACEHOLDER_SECRETS
        or len(set(cleaned)) == 1
    ):
        raise RuntimeError(
            f"{name} is missing, too short (need at least {MIN_SECRET_LENGTH} characters) or a placeholder. "
            "Set a long random value, for example from: python3 -c 'import secrets; print(secrets.token_urlsafe(48))'"
        )
