"""
Shared client for the locally served Qwen model (vLLM, OpenAI-compatible).

The deployed vLLM server has no tool-calling parser enabled, so every
structured interaction uses guided JSON decoding (response_format with a
JSON schema), which has been verified against this deployment.
"""

import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager, contextmanager
from collections.abc import AsyncIterator
from contextvars import ContextVar
from typing import Any

import httpx

from app.core import metrics
from app.core.config import BACKEND_ROOT, config, get_optional_env


logger = logging.getLogger("cie.llm")

MODEL_NAME = config["model"]["name"]
VLLM_BASE_URL = config["model"]["base_url"]
TIMEOUT_SECONDS = config["model"]["timeout_seconds"]
CONTEXT_WINDOW = config["model"]["context_window"]

# Slow background work (plans, roadmaps, summaries) may use a second model.
# It defaults to the chat model, and live student replies never use it.
BACKGROUND_MODEL = get_optional_env("CIE_BACKGROUND_MODEL").strip() or MODEL_NAME

# Model calls made in the current request (sizes and timing only, never
# content). None outside a counselor turn; the turn timer sets a list.
llm_calls: ContextVar[list | None] = ContextVar("llm_calls", default=None)


class LLMError(Exception):
    """Raised when the model is unreachable or returns unusable output."""


class LLMBusy(LLMError):
    """The model has too many calls in flight and the wait ran out. A student sees BUSY_MESSAGE, never a stack trace."""


BUSY_MESSAGE = "The counselor is helping a lot of students right now. Please try again in a minute."


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, "") or default))
    except ValueError:
        return default


# Development default: high enough that every live reply goes straight to vLLM, which batches
# them itself. The gate stays so live replies always beat background jobs. Background work is
# capped low because the A100 holds only ~3 full-length requests in GPU memory (vLLM reports a
# 50k-token KV cache), and vLLM pauses the newest request first when memory runs out.
LLM_CONCURRENCY = _int_env("CIE_LLM_CONCURRENCY", 16)
LLM_BACKGROUND_SLOTS = max(1, min(_int_env("CIE_LLM_BACKGROUND_SLOTS", 2), LLM_CONCURRENCY // 2))
LLM_QUEUE_MAX = _int_env("CIE_LLM_QUEUE_MAX", 64)  # callers allowed to wait; more are turned away at once
LLM_WAIT_SECONDS = _int_env("CIE_LLM_WAIT_SECONDS", 20)  # a live reply waits this long for a slot
LLM_BACKGROUND_WAIT_SECONDS = _int_env("CIE_LLM_BACKGROUND_WAIT_SECONDS", 300)

# True inside background jobs (set by the worker and by background_json/background_completion).
llm_background: ContextVar[bool] = ContextVar("llm_background", default=False)


@contextmanager
def background_priority():
    """Model calls made inside run at background priority (fewer slots)."""

    token = llm_background.set(True)

    try:
        yield
    finally:
        llm_background.reset(token)


class _Gate:
    def __init__(self, slots: int, background_slots: int, queue_max: int) -> None:
        self.loop = asyncio.get_running_loop()
        self.all = asyncio.Semaphore(slots)
        self.background = asyncio.Semaphore(background_slots)
        self.queue_max = queue_max
        self.waiting = 0


_gate: _Gate | None = None


def _get_gate() -> _Gate:
    """Semaphores belong to one event loop, so the gate is made on first use in the running loop."""

    global _gate

    if _gate is None or _gate.loop is not asyncio.get_running_loop():
        _gate = _Gate(LLM_CONCURRENCY, LLM_BACKGROUND_SLOTS, LLM_QUEUE_MAX)

    return _gate


def reset_gate() -> None:
    """For tests: forget the gate so the next call rebuilds it from the current settings."""

    global _gate
    _gate = None


@asynccontextmanager
async def model_slot():
    """Hold one model slot. Raises LLMBusy if the queue is full or the wait times out."""

    gate = _get_gate()
    background = llm_background.get()
    wait = LLM_BACKGROUND_WAIT_SECONDS if background else LLM_WAIT_SECONDS

    priority = "background" if background else "live"

    if gate.waiting >= gate.queue_max:
        metrics.inc("cie_model_busy_rejections_total", priority=priority)
        raise LLMBusy(BUSY_MESSAGE)

    held_background = False
    held_all = False
    gate.waiting += 1

    try:
        async with asyncio.timeout(wait):
            if background:
                await gate.background.acquire()
                held_background = True

            await gate.all.acquire()
            held_all = True
    except TimeoutError:
        if held_background:
            gate.background.release()

        metrics.inc("cie_model_busy_rejections_total", priority=priority)
        raise LLMBusy(BUSY_MESSAGE) from None
    except BaseException:
        if held_background:
            gate.background.release()

        raise
    finally:
        gate.waiting -= 1

    metrics.inc("cie_model_calls_total", priority=priority)
    started = time.monotonic()

    try:
        yield
    finally:
        metrics.observe("cie_model_call_seconds", time.monotonic() - started, priority=priority)

        if held_all:
            gate.all.release()

        if held_background:
            gate.background.release()


class LLMCutOff(LLMError):
    """The response hit max_tokens before the JSON was complete."""


# Used when no profile is active or its chars_per_token is not measured yet.
# Low on purpose: fewer characters per token means more estimated tokens, so
# budgets stay conservative.
DEFAULT_CHARS_PER_TOKEN = 3.0
MAX_CHARS_PER_TOKEN = 4.5  # sane cap: no English tokenizer does better
MIN_CHARS_PER_TOKEN = 1.5
MODELS_DIR = BACKEND_ROOT.parent / "infra" / "models"

_chars_per_token: float | None = None


def load_chars_per_token() -> float:
    """Characters per token from the active profile (CIE_MODEL_PROFILE), cached."""

    global _chars_per_token

    if _chars_per_token is not None:
        return _chars_per_token

    value = DEFAULT_CHARS_PER_TOKEN
    name = get_optional_env("CIE_MODEL_PROFILE").strip()

    if name and "/" not in name and "\\" not in name and ".." not in name:
        try:
            import yaml

            data = yaml.safe_load((MODELS_DIR / f"{name}.yaml").read_text(encoding="utf-8")) or {}
            measured = data.get("chars_per_token")

            if isinstance(measured, (int, float)) and not isinstance(measured, bool) and measured > 0:
                value = min(max(float(measured), MIN_CHARS_PER_TOKEN), MAX_CHARS_PER_TOKEN)
        except (OSError, ValueError, TypeError, yaml.YAMLError):
            logger.warning("Model profile %r unreadable; using the default characters per token", name)

    _chars_per_token = value
    return value


def estimate_tokens(text: str) -> int:
    return max(1, int(len(text) / load_chars_per_token()))


async def chat_completion(
    messages: list[dict[str, Any]],
    *,
    max_tokens: int,
    temperature: float = 0.3,
    schema: dict | None = None,
    schema_name: str = "response",
    model: str | None = None,
) -> str:
    payload: dict[str, Any] = {
        "model": model or MODEL_NAME,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }

    if schema is not None:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": schema_name,
                "schema": schema,
            },
        }

    started = time.monotonic()

    try:
        async with model_slot(), httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(
                f"{VLLM_BASE_URL}/v1/chat/completions",
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPError as exc:
        raise LLMError(f"Model request failed: {exc}") from exc

    choice = data["choices"][0]
    usage = data.get("usage") or {}
    elapsed = time.monotonic() - started

    # Log sizes and timing only, never prompt or response content.
    logger.info(
        "llm %s prompt=%s completion=%s finish=%s %.1fs",
        schema_name,
        usage.get("prompt_tokens"),
        usage.get("completion_tokens"),
        choice.get("finish_reason"),
        elapsed,
    )

    calls = llm_calls.get()

    if calls is not None:
        calls.append(
            {
                "name": schema_name,
                "prompt_tokens": usage.get("prompt_tokens") or 0,
                "completion_tokens": usage.get("completion_tokens") or 0,
                "seconds": round(elapsed, 3),
            }
        )

    if choice.get("finish_reason") == "length" and schema is not None:
        raise LLMCutOff("The model response was cut off before it finished.")

    return choice["message"]["content"] or ""


# How many times a reply that hit max_tokens is continued before giving up.
MAX_CONTINUATIONS = 2


async def chat_stream(
    messages: list[dict[str, Any]],
    *,
    max_tokens: int,
    temperature: float = 0.3,
    name: str = "stream",
    outcome: dict | None = None,
    prefix: str = "",
) -> AsyncIterator[str]:
    """
    Yield the reply's text as vLLM generates it (plain text, no schema).

    A reply is never left cut off: if it hits max_tokens, the model
    continues the same reply (vLLM's continue_final_message) up to
    MAX_CONTINUATIONS times, streaming straight on. outcome, if given,
    gets "finish" ("stop", or "length" if it was still cut after that).
    """

    # With a prefix, the model continues a reply the app already started
    # (the prefix itself is not yielded again).
    produced = prefix
    finish = None

    for round_number in range(MAX_CONTINUATIONS + 1):
        payload: dict[str, Any] = {
            "model": MODEL_NAME,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }

        if round_number or prefix:
            # Pick up exactly where the reply stopped.
            payload["messages"] = [*messages, {"role": "assistant", "content": produced}]
            payload["continue_final_message"] = True
            payload["add_generation_prompt"] = False

        started = time.monotonic()
        first_token = None
        usage: dict = {}
        finish = None

        try:
            async with (
                model_slot(),
                httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client,
                client.stream("POST", f"{VLLM_BASE_URL}/v1/chat/completions", json=payload) as response,
            ):
                response.raise_for_status()

                async for line in response.aiter_lines():
                    if not line.startswith("data: ") or line == "data: [DONE]":
                        continue

                    chunk = json.loads(line[6:])

                    if chunk.get("usage"):
                        usage = chunk["usage"]

                    for choice in chunk.get("choices") or []:
                        finish = choice.get("finish_reason") or finish
                        text = (choice.get("delta") or {}).get("content")

                        if text:
                            if first_token is None:
                                first_token = time.monotonic() - started

                            produced += text
                            yield text
        except httpx.HTTPError as exc:
            raise LLMError(f"Model request failed: {exc}") from exc

        elapsed = time.monotonic() - started
        label = name if not round_number else f"{name}+continue{round_number}"

        logger.info(
            "llm %s prompt=%s completion=%s finish=%s ttft=%.2fs %.1fs",
            label,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            finish,
            first_token or elapsed,
            elapsed,
        )

        calls = llm_calls.get()

        if calls is not None:
            calls.append(
                {
                    "name": label,
                    "prompt_tokens": usage.get("prompt_tokens") or 0,
                    "completion_tokens": usage.get("completion_tokens") or 0,
                    "seconds": round(elapsed, 3),
                    "ttft": round(first_token or elapsed, 3),
                }
            )

        if finish != "length":
            break

    if outcome is not None:
        outcome["finish"] = finish


# Health is checked often (every chat page load), so the answer is cached.
HEALTH_CACHE_SECONDS = 15
_health: dict = {"checked": 0.0, "ok": False}


async def model_healthy() -> bool:
    """True when vLLM answers its health check within 2 seconds."""

    now = time.monotonic()

    if now - _health["checked"] < HEALTH_CACHE_SECONDS:
        return _health["ok"]

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(f"{VLLM_BASE_URL}/health")
            ok = response.status_code == 200
    except httpx.HTTPError:
        ok = False

    _health.update(checked=now, ok=ok)
    return ok


async def warm_up(system_prompt: str) -> None:
    """
    One tiny request so the first student after a restart doesn't wait for
    vLLM to wake, sent with the fixed system prompt so its prefix is cached.
    """

    started = time.monotonic()

    try:
        await chat_completion(
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": "hi"}],
            max_tokens=1,
            temperature=0,
            schema_name="warm_up",
        )
    except LLMError as exc:
        logger.warning("Model warm-up failed: %s", exc)
        return

    logger.info("Model warm-up done in %.1fs", time.monotonic() - started)


async def chat_json(
    messages: list[dict[str, Any]],
    *,
    schema: dict,
    schema_name: str,
    max_tokens: int,
    temperature: float = 0.3,
    model: str | None = None,
) -> dict:
    try:
        content = await chat_completion(
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            schema=schema,
            schema_name=schema_name,
            model=model,
        )
    except LLMCutOff:
        # Sampling occasionally runs on; one cooler retry usually finishes.
        content = await chat_completion(
            messages,
            max_tokens=max_tokens,
            temperature=min(temperature, 0.2),
            schema=schema,
            schema_name=schema_name,
            model=model,
        )

    try:
        # strict=False: the model sometimes copies raw tabs or other control
        # characters from a document into a string, which strict JSON rejects.
        return json.loads(content, strict=False)
    except json.JSONDecodeError as exc:
        raise LLMError("The model returned invalid JSON.") from exc


def untrusted_block(tag: str, text: str) -> str:
    """
    Wrap retrieved or uploaded content so the model treats it as data.

    Any occurrence of the wrapper tag inside the content is neutralized so
    a document cannot close the block early and smuggle instructions.
    """

    cleaned = text.replace(f"<{tag}", f"<​{tag}").replace(
        f"</{tag}", f"<​/{tag}"
    )

    return f"<{tag}>\n{cleaned}\n</{tag}>"


async def background_json(messages: list[dict[str, Any]], **kwargs: Any) -> dict:
    """chat_json for slow background work (plans, roadmaps): the background model."""

    with background_priority():
        return await chat_json(messages, model=BACKGROUND_MODEL, **kwargs)


async def background_completion(messages: list[dict[str, Any]], **kwargs: Any) -> str:
    """chat_completion for background work (summaries): the background model."""

    with background_priority():
        return await chat_completion(messages, model=BACKGROUND_MODEL, **kwargs)
