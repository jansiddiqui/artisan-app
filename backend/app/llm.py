"""The ONE Gemini wrapper. Every LLM call in the project goes through this module.

Features:
  - text or structured JSON output (validated against a Pydantic model)
  - optional image input (bytes + mime type)
  - per-attempt timeout (GEMINI_TIMEOUT_S, default 60 s)
  - up to 3 attempts with exponential backoff on API errors / invalid JSON
  - optional fallback: if the main model fails all attempts with 503/timeout,
    GEMINI_FALLBACK_MODEL is tried once (only when ALLOW_FALLBACK is true;
    eval scripts set it to false so all results come from one model)
  - one row per call in `llm_calls` (model actually used, latency, tokens, ok, error);
    a logging failure never breaks the actual call.

SDK usage follows the google-genai README (v3.6.1):
  client.models.generate_content(model=..., contents=[...], config=types.GenerateContentConfig(...))
"""

import logging
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, TypeVar

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app import db
from app.config import get_settings

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 1.0  # waits 1s, then 2s between attempts
# Client errors (4xx) are not retried, except timeouts and rate limits.
RETRYABLE_CLIENT_CODES = {408, 429}
# Server errors that mean "model overloaded / too slow": these trigger the fallback model.
FALLBACK_SERVER_CODES = {503, 504}
GEMINI_API_VERSION = "v1beta"

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)

# Indirection so tests can skip real sleeping.
_sleep: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class ImageInput:
    """An image passed to Gemini: raw bytes plus mime type (e.g. 'image/jpeg')."""

    data: bytes
    mime_type: str


class LLMError(RuntimeError):
    """Raised when all attempts (and the fallback, if any) fail."""


@lru_cache
def get_client() -> genai.Client:
    """Create the Gemini client once, with a per-request timeout."""
    s = get_settings()
    if not s.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set in backend/.env")
    return genai.Client(
        api_key=s.GEMINI_API_KEY,
        http_options=types.HttpOptions(
            timeout=int(s.GEMINI_TIMEOUT_S * 1000),  # milliseconds
            # SDK 3.x defaults to "v1", which does not serve preview models
            # (e.g. gemini-3-flash-preview returns 404 there). v1beta serves all models.
            api_version=GEMINI_API_VERSION,
        ),
    )


def generate_text(
    prompt: str,
    images: list[ImageInput] | None = None,
    *,
    node: str,
    variant: str | None = None,
) -> str:
    """Plain-text generation. Returns the model's text."""
    return _call(prompt, images, node=node, variant=variant, config=None, parse=_parse_text)


def generate_json(
    prompt: str,
    schema: type[M],
    images: list[ImageInput] | None = None,
    *,
    node: str,
    variant: str | None = None,
) -> M:
    """Structured generation. Gemini is constrained to `schema`'s JSON schema and the
    result is validated with Pydantic; invalid JSON counts as a failed attempt."""
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_json_schema=schema.model_json_schema(),
    )
    return _call(
        prompt,
        images,
        node=node,
        variant=variant,
        config=config,
        parse=lambda resp: schema.model_validate_json(_strip_code_fence(_parse_text(resp))),
    )


# ---------------------------------------------------------------- internals


@dataclass
class _Usage:
    input_tokens: int = 0
    output_tokens: int = 0


def _call(
    prompt: str,
    images: list[ImageInput] | None,
    *,
    node: str,
    variant: str | None,
    config: types.GenerateContentConfig | None,
    parse: Callable[[types.GenerateContentResponse], T],
) -> T:
    s = get_settings()
    contents: list[types.Part | str] = [
        types.Part.from_bytes(data=img.data, mime_type=img.mime_type) for img in images or []
    ]
    contents.append(prompt)

    start = time.perf_counter()
    usage = _Usage()  # summed over every attempt (failed attempts still cost tokens)

    # 1) main model, up to MAX_ATTEMPTS
    model = s.GEMINI_MODEL
    result, error = _attempts(model, contents, config, parse, usage, MAX_ATTEMPTS, node)
    note = None

    # 2) fallback model, once, only for "overloaded/slow" failures
    fallback = s.GEMINI_FALLBACK_MODEL
    if (
        error is not None
        and s.ALLOW_FALLBACK
        and fallback
        and fallback != model
        and _should_fallback(error)
    ):
        logger.warning("LLM %s: %s failed (%r); trying fallback %s", node, model, error, fallback)
        note = f"fallback from {model}: {error!r}"
        model = fallback
        result, error = _attempts(model, contents, config, parse, usage, 1, node)

    if error is None:
        # On success via fallback, `error` records why the main model was skipped.
        _log_call(node, variant, model, start, usage, ok=True, error=note)
        return result  # type: ignore[return-value]

    full_error = f"{note}; then {error!r}" if note else repr(error)
    _log_call(node, variant, model, start, usage, ok=False, error=full_error)
    raise LLMError(f"LLM call '{node}' failed: {full_error}") from error


def _attempts(
    model: str,
    contents: list[types.Part | str],
    config: types.GenerateContentConfig | None,
    parse: Callable[[types.GenerateContentResponse], T],
    usage: _Usage,
    max_attempts: int,
    node: str,
) -> tuple[T | None, Exception | None]:
    """Try `model` up to `max_attempts` times. Returns (result, None) or (None, last_error)."""
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = get_client().models.generate_content(
                model=model, contents=contents, config=config
            )
            meta = resp.usage_metadata
            if meta is not None:
                usage.input_tokens += meta.prompt_token_count or 0
                # Thinking tokens are billed as output, so include them.
                usage.output_tokens += (meta.candidates_token_count or 0) + (
                    meta.thoughts_token_count or 0
                )
            return parse(resp), None
        except Exception as e:  # noqa: BLE001 - classified below
            last_error = e
            logger.warning("LLM %s [%s] attempt %d/%d failed: %r", node, model, attempt, max_attempts, e)
            if not _is_retryable(e) or attempt == max_attempts:
                break
            _sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
    return None, last_error


def _is_retryable(e: Exception) -> bool:
    if isinstance(e, RuntimeError) and "is not set" in str(e):
        return False  # missing config: retrying won't help
    if isinstance(e, errors.ClientError):
        if e.code == 429 and "PerDay" in str(e):
            return False  # daily quota used up: retrying within seconds cannot succeed
        return e.code in RETRYABLE_CLIENT_CODES
    return True  # server errors, network errors/timeouts, empty/invalid JSON


def _should_fallback(e: Exception) -> bool:
    """Only an overloaded or slow model justifies switching models."""
    if isinstance(e, errors.ServerError):
        return e.code in FALLBACK_SERVER_CODES
    return _is_timeout(e)


def _is_timeout(e: Exception) -> bool:
    """The SDK may send requests with `httpx` or its fork `httpx2`; their timeout classes
    are unrelated, so match on the class hierarchy name instead of one import."""
    if isinstance(e, (httpx.TimeoutException, TimeoutError)):
        return True
    return any(cls.__name__ == "TimeoutException" for cls in type(e).__mro__)


def _parse_text(resp: types.GenerateContentResponse) -> str:
    text = resp.text
    if not text:
        raise ValueError("empty response from model")
    return text


def _strip_code_fence(text: str) -> str:
    """Defensive: remove ```json ... ``` if the model wraps its output anyway."""
    m = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text, flags=re.DOTALL)
    return m.group(1) if m else text


def _log_call(
    node: str,
    variant: str | None,
    model: str,
    start: float,
    usage: _Usage,
    *,
    ok: bool,
    error: str | None,
) -> None:
    """Write one llm_calls row. Never raises."""
    row = {
        "node": node,
        "variant": variant,
        "model": model,
        "latency_ms": int((time.perf_counter() - start) * 1000),
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "ok": ok,
        "error": error[:1000] if error else None,
    }
    try:
        db.log_llm_call(row)
    except Exception as e:  # noqa: BLE001 - logging must never break the main call
        logger.warning("Could not log llm_call row: %r", e)
