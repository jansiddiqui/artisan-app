"""The ONE Gemini wrapper. Every LLM call in the project goes through this module.

Features:
  - text or structured JSON output (validated against a Pydantic model)
  - optional image input (bytes + mime type)
  - up to 3 attempts with exponential backoff on API errors / invalid JSON
  - one row per call in the `llm_calls` table (latency, tokens, ok, error);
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
    """Raised when all attempts fail."""


@lru_cache
def get_client() -> genai.Client:
    """Create the Gemini client once."""
    key = get_settings().GEMINI_API_KEY
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set in backend/.env")
    return genai.Client(api_key=key)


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


def _call(
    prompt: str,
    images: list[ImageInput] | None,
    *,
    node: str,
    variant: str | None,
    config: types.GenerateContentConfig | None,
    parse: Callable[[types.GenerateContentResponse], T],
) -> T:
    model = get_settings().GEMINI_MODEL
    contents: list[types.Part | str] = [
        types.Part.from_bytes(data=img.data, mime_type=img.mime_type) for img in images or []
    ]
    contents.append(prompt)

    start = time.perf_counter()
    input_tokens = output_tokens = 0
    last_error: Exception | None = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = get_client().models.generate_content(
                model=model, contents=contents, config=config
            )
            # Count tokens for every attempt (failed attempts still cost tokens).
            usage = resp.usage_metadata
            if usage is not None:
                input_tokens += usage.prompt_token_count or 0
                # Thinking tokens are billed as output, so include them.
                output_tokens += (usage.candidates_token_count or 0) + (
                    usage.thoughts_token_count or 0
                )
            result = parse(resp)
        except Exception as e:  # noqa: BLE001 - we classify below
            last_error = e
            logger.warning("LLM %s attempt %d/%d failed: %r", node, attempt, MAX_ATTEMPTS, e)
            if not _is_retryable(e) or attempt == MAX_ATTEMPTS:
                break
            _sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
            continue

        _log_call(node, variant, model, start, input_tokens, output_tokens, ok=True, error=None)
        return result

    _log_call(
        node, variant, model, start, input_tokens, output_tokens, ok=False, error=repr(last_error)
    )
    raise LLMError(f"LLM call '{node}' failed: {last_error!r}") from last_error


def _is_retryable(e: Exception) -> bool:
    if isinstance(e, RuntimeError) and "is not set" in str(e):
        return False  # missing config: retrying won't help
    if isinstance(e, errors.ClientError):
        return e.code in RETRYABLE_CLIENT_CODES
    return True  # server errors, network errors, empty/invalid JSON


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
    input_tokens: int,
    output_tokens: int,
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
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "ok": ok,
        "error": error[:1000] if error else None,
    }
    try:
        db.log_llm_call(row)
    except Exception as e:  # noqa: BLE001 - logging must never break the main call
        logger.warning("Could not log llm_call row: %r", e)
