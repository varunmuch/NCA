"""
Probe the served model: can it do what the counselor needs?

Tests guided JSON that obeys a schema, streaming that arrives in pieces, a
prompt that nearly fills the context window, characters per token (the
server's /tokenize) and time to first token. Sends only synthetic text.

Usage (from backend/, model served):
  .venv/bin/python -m scripts.check_model [--json] [--base-url URL] [--model NAME]

With --json the last stdout line is `METRICS {...}`.
Exit 0 all pass, 1 something failed, 3 server unreachable.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.llm import CONTEXT_WINDOW, MODEL_NAME, VLLM_BASE_URL  # noqa: E402


SCHEMA = {
    "type": "object",
    "properties": {
        "career": {"type": "string"},
        "fit": {"type": "string", "enum": ["low", "medium", "high"]},
        "next_steps": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "years_of_study": {"type": "integer"},
    },
    "required": ["career", "fit", "next_steps", "years_of_study"],
    "additionalProperties": False,
}

# Synthetic student-like text (no real student data).
SAMPLE_TEXT = (
    "I'm in 10th grade and I like art class, biology and video games. "
    "I want to be a nurse but I'm not sure what classes I should take. "
    "My GPA is 3.4 and I volunteered 40 hours at the community center. "
    "Can you make me a plan for this summer? My mom thinks I should look at "
    "community college first because it costs less. What scholarships are there "
    "for students in Florida who want to study healthcare? I also play the "
    "trumpet in the band and I'm on the robotics team, so maybe engineering?"
)

NEEDLE = "7491"


class Unreachable(Exception):
    pass


def _post(client: httpx.Client, base: str, path: str, payload: dict) -> httpx.Response:
    try:
        return client.post(f"{base}{path}", json=payload)
    except httpx.TransportError as exc:
        raise Unreachable(str(exc)) from exc


def validate(value, schema: dict) -> bool:
    """Small JSON-schema check (type, enum, properties, required, items, minItems)."""

    kind = schema.get("type")
    checks = {
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
    }

    if kind and not checks[kind](value):
        return False

    if "enum" in schema and value not in schema["enum"]:
        return False

    if kind == "object":
        props = schema.get("properties", {})

        if any(key not in value for key in schema.get("required", [])):
            return False

        if schema.get("additionalProperties") is False and any(key not in props for key in value):
            return False

        return all(validate(value[key], sub) for key, sub in props.items() if key in value)

    if kind == "array":
        if len(value) < schema.get("minItems", 0):
            return False

        return all(validate(item, schema["items"]) for item in value) if "items" in schema else True

    return True


def check_guided_json(client, base, model) -> bool:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Suggest one career for a student who likes biology and helping people. Answer in JSON."}],
        "max_tokens": 300,
        "temperature": 0,
        "response_format": {"type": "json_schema", "json_schema": {"name": "probe", "schema": SCHEMA}},
    }

    response = _post(client, base, "/v1/chat/completions", payload)

    if response.status_code != 200:
        return False

    try:
        choice = response.json()["choices"][0]

        if choice.get("finish_reason") == "length":
            return False

        return validate(json.loads(choice["message"]["content"]), SCHEMA)
    except (KeyError, IndexError, ValueError, TypeError):
        return False


def check_streaming(client, base, model) -> tuple[bool, float | None]:
    """Streaming passes when several text chunks arrive at different times."""

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Count from 1 to 40, separated by spaces."}],
        "max_tokens": 200,
        "temperature": 0,
        "stream": True,
    }
    started = time.monotonic()
    stamps: list[float] = []

    try:
        with client.stream("POST", f"{base}/v1/chat/completions", json=payload) as response:
            if response.status_code != 200:
                return False, None

            for line in response.iter_lines():
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue

                try:
                    chunk = json.loads(line[6:])
                except ValueError:
                    return False, None

                for choice in chunk.get("choices") or []:
                    if (choice.get("delta") or {}).get("content"):
                        stamps.append(time.monotonic() - started)
    except httpx.TransportError as exc:
        raise Unreachable(str(exc)) from exc

    if not stamps:
        return False, None

    # Incremental: many chunks, and the last is later than the first.
    return len(stamps) >= 3 and stamps[-1] > stamps[0], stamps[0]


def tokenize_count(client, base, model, text: str) -> int | None:
    try:
        response = _post(client, base, "/tokenize", {"model": model, "prompt": text, "add_special_tokens": False})

        if response.status_code != 200:
            return None

        data = response.json()
        return data.get("count") if isinstance(data.get("count"), int) else len(data["tokens"])
    except (KeyError, ValueError, TypeError):
        return None


def measure_chars_per_token(client, base, model, text: str = SAMPLE_TEXT) -> float | None:
    count = tokenize_count(client, base, model, text)
    return round(len(text) / count, 3) if count else None


def build_filler(client, base, model, target_tokens: int) -> str:
    """Varied filler close to target_tokens, sized by the server's own tokenizer."""

    def block(start: int, n: int) -> str:
        return " ".join(
            f"Note {i}: the club met on day {i % 28 + 1} and talked about topic {i * 7 % 101}."
            for i in range(start, start + n)
        )

    sample = block(0, 200)
    count = tokenize_count(client, base, model, sample)
    per_note = (count / 200) if count else len(sample) / 200 / 3.0  # fall back conservatively
    notes = max(1, int(target_tokens / per_note))
    half = notes // 2
    return block(0, half) + f"\nThe secret locker code is {NEEDLE}.\n" + block(half, notes - half)


def check_full_context(client, base, model, window: int) -> bool:
    target = max(1000, window - 1500)  # room for the question and the answer
    filler = build_filler(client, base, model, target)
    payload = {
        "model": model,
        "messages": [
            {"role": "user", "content": filler + "\n\nWhat is the secret locker code? Answer with just the number."}
        ],
        "max_tokens": 40,
        "temperature": 0,
    }

    response = _post(client, base, "/v1/chat/completions", payload)

    if response.status_code != 200:
        return False

    try:
        return NEEDLE in (response.json()["choices"][0]["message"]["content"] or "")
    except (KeyError, IndexError, ValueError, TypeError):
        return False


def served_model(client, base) -> str | None:
    try:
        data = client.get(f"{base}/v1/models").json()["data"][0]
        return data.get("root") or data.get("id")
    except (KeyError, IndexError, ValueError, TypeError, httpx.HTTPError):
        return None


def run(base: str, model: str, window: int, timeout: float = 300) -> dict:
    """All checks. Raises Unreachable if the server cannot be reached."""

    with httpx.Client(timeout=timeout) as client:
        try:
            client.get(f"{base}/health")
        except httpx.TransportError as exc:
            raise Unreachable(str(exc)) from exc

        guided = check_guided_json(client, base, model)
        streaming, ttft = check_streaming(client, base, model)
        full = check_full_context(client, base, model, window)
        cpt = measure_chars_per_token(client, base, model)

        return {
            "guided_json_ok": 1.0 if guided else 0.0,
            "streaming_ok": 1.0 if streaming else 0.0,
            "full_context_ok": 1.0 if full else 0.0,
            "chars_per_token": cpt,
            "ttft_s": round(ttft, 3) if ttft is not None else None,
            "model": served_model(client, base) or model,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="print a final METRICS line")
    parser.add_argument("--base-url", default=VLLM_BASE_URL)
    parser.add_argument("--model", default=MODEL_NAME)
    parser.add_argument("--window", type=int, default=CONTEXT_WINDOW)
    args = parser.parse_args(argv)

    try:
        metrics = run(args.base_url.rstrip("/"), args.model, args.window)
    except Unreachable as exc:
        print(f"Model server not reachable at {args.base_url}: {exc}")
        return 3

    for key in ("guided_json_ok", "streaming_ok", "full_context_ok"):
        print(f"{'PASS' if metrics[key] >= 1.0 else 'FAIL'}  {key}")

    print(f"chars_per_token {metrics['chars_per_token']}   ttft_s {metrics['ttft_s']}   model {metrics['model']}")

    if args.json:
        print("METRICS " + json.dumps(metrics))

    ok = all(metrics[key] >= 1.0 for key in ("guided_json_ok", "streaming_ok", "full_context_ok"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
