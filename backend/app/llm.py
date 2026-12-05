"""The ONE LLM wrapper. Every LLM call in the project goes through this module.

Providers (env LLM_PROVIDER, or llm.overrides(...) per run):
  gemini  google-genai SDK                         (GEMINI_MODEL / GEMINI_FALLBACK_MODEL)
  groq    Groq's OpenAI-compatible API, openai SDK  (GROQ_MODEL / GROQ_FALLBACK_MODEL)

Both providers get exactly the same behaviour:
  - text, structured JSON (validated with Pydantic) and tool calling
  - optional image input (bytes + mime type; Groq receives base64 data URLs)
  - per-attempt timeout (GEMINI_TIMEOUT_S, default 60 s, used for both providers)
  - up to 3 attempts with exponential backoff on API errors / invalid JSON
  - fallback model tried once after 503/504/timeout, only when ALLOW_FALLBACK is true,
    never for billing errors, and never for image calls if the fallback can't read images
  - error mapping: 402/billing -> credits, 429 -> quota, 5xx/timeout -> busy (see LLMError)
  - daily cap on live calls (app/limits.py)
  - one llm_calls row per call: provider, exact model used, latency, tokens, ok, error.
    A logging failure never breaks the actual call.

Gemini SDK usage follows the google-genai README (v3.6.1); Groq follows
https://console.groq.com/docs/openai (base URL https://api.groq.com/openai/v1).
"""

import base64
import json
import logging
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Iterator, TypeVar

import httpx
import openai
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app import db, fake_llm, limits
from app.config import get_settings

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 1.0  # waits 1s, then 2s between attempts
# Client errors (4xx) are not retried, except timeouts and rate limits.
RETRYABLE_CLIENT_CODES = {408, 429}
# "Model overloaded / too slow": these trigger the fallback model.
# (498 = Groq "capacity exceeded".)
FALLBACK_SERVER_CODES = {498, 503, 504}
GEMINI_API_VERSION = "v1beta"

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)

# Indirection so tests can skip real sleeping.
_sleep: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class ImageInput:
    """An image passed to the model: raw bytes plus mime type (e.g. 'image/jpeg')."""

    data: bytes
    mime_type: str


class LLMError(RuntimeError):
    """Raised when all attempts (and the fallback, if any) fail.

    `kind` tells the API which clear error to return:
      credits = billing / prepayment credits used up (402)   -> 503 ai_credits_exhausted
      quota   = rate or daily quota exceeded (429)           -> 503 ai_quota
      busy    = overloaded (500/503/504) or timed out        -> 502 ai_busy
      other   = anything else (bad output, config, 4xx)      -> 502 ai_error
    """

    def __init__(self, message: str, kind: str = "other") -> None:
        super().__init__(message)
        self.kind = kind


# ================================================================ configuration


@dataclass(frozen=True)
class LLMConfig:
    provider: str          # "gemini" | "groq"
    model: str
    fallback_model: str
    allow_fallback: bool


_overrides: ContextVar[dict[str, Any]] = ContextVar("llm_overrides", default={})


@contextmanager
def overrides(*, provider: str | None = None, model: str | None = None,
              fallback_model: str | None = None, allow_fallback: bool | None = None) -> Iterator[None]:
    """Run a block with a different provider/model, e.g. for one evaluation run:

        with llm.overrides(provider="groq", model="qwen/qwen3.8-27b", allow_fallback=False):
            run_variant(...)

    Unset values keep the environment's settings. Safe with threads/async (contextvars).
    """
    new = {k: v for k, v in {"provider": provider, "model": model, "fallback_model": fallback_model,
                             "allow_fallback": allow_fallback}.items() if v is not None}
    if new.get("provider") not in (None, "gemini", "groq"):
        raise ValueError(f"unknown LLM provider {new['provider']!r}")
    token = _overrides.set({**_overrides.get(), **new})
    try:
        yield
    finally:
        _overrides.reset(token)


def current_config() -> LLMConfig:
    s, o = get_settings(), _overrides.get()
    provider = o.get("provider", s.LLM_PROVIDER)
    if provider == "groq":
        model, fallback = s.GROQ_MODEL, s.GROQ_FALLBACK_MODEL
    else:
        model, fallback = s.GEMINI_MODEL, s.GEMINI_FALLBACK_MODEL
    return LLMConfig(
        provider=provider,
        model=o.get("model", model),
        fallback_model=o.get("fallback_model", fallback),
        allow_fallback=o.get("allow_fallback", s.ALLOW_FALLBACK),
    )


def _csv(value: str) -> set[str]:
    return {x.strip() for x in value.split(",") if x.strip()}


# ================================================================ clients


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


@lru_cache
def get_groq_client() -> openai.OpenAI:
    """Create the Groq client once (OpenAI-compatible API). Retries are ours, not the SDK's."""
    s = get_settings()
    if not s.GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not set in backend/.env")
    return openai.OpenAI(api_key=s.GROQ_API_KEY, base_url=s.GROQ_BASE_URL,
                         timeout=s.GEMINI_TIMEOUT_S, max_retries=0)


# ================================================================ public API


def generate_text(
    prompt: str,
    images: list[ImageInput] | None = None,
    *,
    node: str,
    variant: str | None = None,
) -> str:
    """Plain-text generation. Returns the model's text."""
    if _fake_mode():
        return _fake(node, variant, lambda: fake_llm.generate_text(prompt, images, node))
    cfg = current_config()
    if cfg.provider == "groq":
        messages = _groq_messages(prompt, images)
        return _with_retries(node=node, variant=variant, cfg=cfg, images=images,
                             attempt=_groq_attempt(lambda model: {"messages": messages}, _groq_text))
    return _with_retries(node=node, variant=variant, cfg=cfg, images=images,
                         attempt=_gemini_attempt(_contents(prompt, images), None, _parse_text))


def generate_json(
    prompt: str,
    schema: type[M],
    images: list[ImageInput] | None = None,
    *,
    node: str,
    variant: str | None = None,
) -> M:
    """Structured generation, validated with Pydantic; invalid JSON counts as a failed
    attempt (retried). Gemini: response_json_schema. Groq: json_schema mode where the model
    supports it, otherwise json_object mode with the schema in the prompt."""
    if _fake_mode():
        return _fake(node, variant, lambda: fake_llm.generate_json(prompt, schema, images, node))
    cfg = current_config()
    validate = lambda text: schema.model_validate_json(_strip_code_fence(text))  # noqa: E731
    if cfg.provider == "groq":
        json_schema = schema.model_json_schema()
        messages = _groq_messages(prompt + _json_instruction(json_schema), images)
        return _with_retries(
            node=node, variant=variant, cfg=cfg, images=images,
            attempt=_groq_attempt(
                lambda model: {"messages": messages, "response_format": _groq_response_format(model, schema)},
                lambda resp: validate(_groq_text(resp))),
        )
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_json_schema=schema.model_json_schema(),
    )
    return _with_retries(node=node, variant=variant, cfg=cfg, images=images,
                         attempt=_gemini_attempt(_contents(prompt, images), config,
                                                 lambda resp: validate(_parse_text(resp))))


# ---------------------------------------------------------------- tool agent


@dataclass(frozen=True)
class Tool:
    """A function the model may call. `parameters` is the JSON schema of its arguments;
    `fn` receives them as keyword arguments and returns a JSON-able dict."""

    name: str
    description: str
    parameters: dict[str, Any]
    fn: Callable[..., dict[str, Any]]


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    result: dict[str, Any]


def run_tool_agent(
    prompt: str,
    tools: list[Tool],
    *,
    node: str,
    variant: str | None = None,
    max_steps: int = 3,
    stop_when: Callable[[list[ToolCall]], bool] | None = None,
) -> list[ToolCall]:
    """Function calling, executed by us (never automatically by an SDK).

    Each step is ONE model call (logged as one llm_calls row). The model may request
    several tools in one step; we run them and send the results back. The loop ends when
    the model requests no more tools, `stop_when(calls)` is true, or after `max_steps`.
    Returns every executed call with its result. Tool errors are returned to the model
    as {"error": ...} instead of raising.
    """
    by_name = {t.name: t for t in tools}
    if _fake_mode():  # one fake round asking for state + pricing
        requests = fake_llm.tool_requests(list(by_name))
        return _fake(node, variant, lambda: [
            ToolCall(name, args, _run_tool(by_name[name], name, args)) for name, args in requests])
    cfg = current_config()
    if cfg.provider == "groq":
        return _groq_tool_agent(prompt, tools, by_name, node=node, variant=variant, cfg=cfg,
                                max_steps=max_steps, stop_when=stop_when)

    config = types.GenerateContentConfig(
        tools=[types.Tool(function_declarations=[
            types.FunctionDeclaration(name=t.name, description=t.description,
                                      parameters_json_schema=t.parameters)
            for t in tools
        ])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    contents: list[Any] = [types.Content(role="user", parts=[types.Part.from_text(text=prompt)])]
    executed: list[ToolCall] = []

    for _ in range(max_steps):
        resp = _with_retries(node=node, variant=variant, cfg=cfg, images=None,
                             attempt=_gemini_attempt(contents, config, _parse_tool_turn))
        requested = resp.function_calls or []
        if not requested:
            break
        # Keep the model's turn as-is (it carries Gemini's thought signatures).
        contents.append(resp.candidates[0].content)
        parts = []
        for fc in requested:
            args = dict(fc.args or {})
            result = _run_tool(by_name.get(fc.name or ""), fc.name or "", args)
            executed.append(ToolCall(fc.name or "", args, result))
            parts.append(types.Part(function_response=types.FunctionResponse(
                id=fc.id, name=fc.name, response=result)))
        contents.append(types.Content(role="user", parts=parts))
        if stop_when is not None and stop_when(executed):
            break
    return executed


def _run_tool(tool: Tool | None, name: str, args: dict[str, Any]) -> dict[str, Any]:
    if tool is None:
        return {"error": f"unknown tool '{name}'"}
    try:
        return tool.fn(**args)
    except Exception as e:  # noqa: BLE001 - the model gets the error message back
        return {"error": f"{type(e).__name__}: {e}"}


# ================================================================ Gemini path


def _contents(prompt: str, images: list[ImageInput] | None) -> list[Any]:
    parts: list[Any] = [
        types.Part.from_bytes(data=img.data, mime_type=img.mime_type) for img in images or []
    ]
    parts.append(prompt)
    return parts


def _gemini_attempt(contents: list[Any], config: types.GenerateContentConfig | None,
                    parse: Callable[[types.GenerateContentResponse], T]) -> Callable[[str, "_Usage"], T]:
    def attempt(model: str, usage: _Usage) -> T:
        resp = get_client().models.generate_content(model=model, contents=contents, config=config)
        meta = resp.usage_metadata
        if meta is not None:
            usage.input_tokens += meta.prompt_token_count or 0
            # Thinking tokens are billed as output, so include them.
            usage.output_tokens += (meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)
        return parse(resp)
    return attempt


def _parse_text(resp: types.GenerateContentResponse) -> str:
    text = resp.text
    if not text:
        raise ValueError("empty response from model")
    return text


def _parse_tool_turn(resp: types.GenerateContentResponse) -> types.GenerateContentResponse:
    if not resp.candidates or resp.candidates[0].content is None:
        raise ValueError("empty response from model")
    return resp


# ================================================================ Groq path


def _groq_messages(prompt: str, images: list[ImageInput] | None) -> list[dict[str, Any]]:
    """One user message; images as base64 data URLs (images are already resized to
    <= 1024 px JPEG by the catalog step, far below Groq's size limit)."""
    if not images:
        return [{"role": "user", "content": prompt}]
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for img in images:
        b64 = base64.b64encode(img.data).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:{img.mime_type};base64,{b64}"}})
    return [{"role": "user", "content": content}]


def _json_instruction(json_schema: dict[str, Any]) -> str:
    """Appended to Groq JSON prompts: required for json_object mode, and helps best-effort
    json_schema mode. The reply is validated with Pydantic either way."""
    return ("\n\nRespond with ONLY a JSON object (no prose, no code fences) that matches this "
            f"JSON schema:\n{json.dumps(json_schema, ensure_ascii=False)}")


def _groq_response_format(model: str, schema: type[BaseModel]) -> dict[str, Any]:
    """json_schema mode where Groq supports it (best-effort, strict=false: strict mode would
    need every field required and no defaults), otherwise json_object mode."""
    if model in _csv(get_settings().GROQ_JSON_SCHEMA_MODELS):
        return {"type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema(), "strict": False}}
    return {"type": "json_object"}


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


def _groq_text(resp: Any) -> str:
    """Message text without reasoning blocks some models put in the content."""
    content = resp.choices[0].message.content if resp.choices else None
    text = _THINK.sub("", content or "").strip()
    if not text:
        raise ValueError("empty response from model")
    return text


def _groq_attempt(build: Callable[[str], dict[str, Any]], parse: Callable[[Any], T]) -> Callable[[str, "_Usage"], T]:
    """`build(model)` returns the chat.completions.create kwargs (they can depend on the
    model, e.g. json_schema vs json_object for the fallback model)."""
    def attempt(model: str, usage: _Usage) -> T:
        resp = get_groq_client().chat.completions.create(model=model, **build(model))
        u = getattr(resp, "usage", None)
        if u is not None:
            usage.input_tokens += getattr(u, "prompt_tokens", 0) or 0
            usage.output_tokens += getattr(u, "completion_tokens", 0) or 0  # includes reasoning tokens
        return parse(resp)
    return attempt


def _groq_tool_agent(prompt: str, tools: list[Tool], by_name: dict[str, Tool], *, node: str,
                     variant: str | None, cfg: LLMConfig, max_steps: int,
                     stop_when: Callable[[list[ToolCall]], bool] | None) -> list[ToolCall]:
    """Same loop as Gemini, in the OpenAI tools format."""
    tool_specs = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                    "parameters": t.parameters}} for t in tools]
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    executed: list[ToolCall] = []

    def message_of(resp: Any) -> Any:
        if not resp.choices:
            raise ValueError("empty response from model")
        return resp.choices[0].message

    for _ in range(max_steps):
        msg = _with_retries(
            node=node, variant=variant, cfg=cfg, images=None,
            attempt=_groq_attempt(lambda model: {"messages": messages, "tools": tool_specs,
                                                 "tool_choice": "auto"}, message_of))
        requested = msg.tool_calls or []
        if not requested:
            break
        messages.append({
            "role": "assistant",
            "content": msg.content or None,
            "tool_calls": [{"id": c.id, "type": "function",
                            "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"}}
                           for c in requested],
        })
        for c in requested:
            name = c.function.name or ""
            try:
                args = json.loads(c.function.arguments or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments must be a JSON object")
            except ValueError as e:
                args, result = {}, {"error": f"invalid tool arguments: {e}"}
            else:
                result = _run_tool(by_name.get(name), name, args)
            executed.append(ToolCall(name, args, result))
            messages.append({"role": "tool", "tool_call_id": c.id,
                             "content": json.dumps(result, ensure_ascii=False, default=str)})
        if stop_when is not None and stop_when(executed):
            break
    return executed


# ================================================================ shared core


@dataclass
class _Usage:
    input_tokens: int = 0
    output_tokens: int = 0


def _with_retries(*, node: str, variant: str | None, cfg: LLMConfig, images: list[ImageInput] | None,
                  attempt: Callable[[str, _Usage], T]) -> T:
    """Daily cap, retries, fallback, error mapping and logging: identical for every provider."""
    if images and cfg.provider == "groq" and cfg.model not in _csv(get_settings().GROQ_VISION_MODELS):
        raise LLMError(f"LLM call '{node}': model {cfg.model} cannot read images "
                       f"(set GROQ_MODEL to a vision model, see GROQ_VISION_MODELS)")
    # Daily cap on live calls: raises DailyLimitError (-> HTTP 503) before calling the provider.
    limits.daily_budget.check()
    limits.daily_budget.record()  # this call will write one llm_calls row
    start = time.perf_counter()
    usage = _Usage()  # summed over every attempt (failed attempts still cost tokens)

    # 1) main model, up to MAX_ATTEMPTS
    model = cfg.model
    result, error = _attempts(attempt, model, usage, MAX_ATTEMPTS, node)
    note = None

    # 2) fallback model, once, only for "overloaded/slow" failures
    fallback = cfg.fallback_model
    if (
        error is not None
        and cfg.allow_fallback
        and fallback
        and fallback != model
        and _should_fallback(error)
        and _fallback_can_handle(cfg, fallback, images)
    ):
        logger.warning("LLM %s: %s failed (%r); trying fallback %s", node, model, error, fallback)
        note = f"fallback from {model}: {error!r}"
        model = fallback
        result, error = _attempts(attempt, model, usage, 1, node)

    if error is None:
        # On success via fallback, `error` records why the main model was skipped.
        _log_call(node, variant, cfg.provider, model, start, usage, ok=True, error=note)
        return result  # type: ignore[return-value]

    full_error = f"{note}; then {error!r}" if note else repr(error)
    _log_call(node, variant, cfg.provider, model, start, usage, ok=False, error=full_error)
    raise LLMError(f"LLM call '{node}' failed: {full_error}", kind=error_kind(error)) from error


def _fallback_can_handle(cfg: LLMConfig, fallback: str, images: list[ImageInput] | None) -> bool:
    """Gemini models all read images; on Groq the fallback must be a vision model too."""
    return not images or cfg.provider != "groq" or fallback in _csv(get_settings().GROQ_VISION_MODELS)


def _attempts(attempt: Callable[[str, _Usage], T], model: str, usage: _Usage, max_attempts: int,
              node: str) -> tuple[T | None, Exception | None]:
    """Try `model` up to `max_attempts` times. Returns (result, None) or (None, last_error)."""
    last_error: Exception | None = None
    for n in range(1, max_attempts + 1):
        try:
            return attempt(model, usage), None
        except Exception as e:  # noqa: BLE001 - classified below
            last_error = e
            logger.warning("LLM %s [%s] attempt %d/%d failed: %r", node, model, n, max_attempts, e)
            if not _is_retryable(e) or n == max_attempts:
                break
            _sleep(BACKOFF_SECONDS * 2 ** (n - 1))
    return None, last_error


# ---------------------------------------------------------------- error classification

_BILLING_MARKERS = ("prepayment credits", "credits are depleted", "billing", "payment required",
                    "insufficient balance", "insufficient_quota")
_DAILY_MARKERS = ("perday", "per day", "tokens per day", "requests per day")
# Groq rejects a reply the MODEL got wrong (a misspelt tool name, JSON that fails the schema)
# with a 400. That is bad model output, not a bad request, so it is retried like invalid JSON.
_BAD_GENERATION_MARKERS = ("tool call validation failed", "json_validate_failed", "failed_generation")


def _status(e: BaseException) -> int | None:
    """HTTP status of a provider error (Gemini APIError or OpenAI-SDK APIStatusError)."""
    if isinstance(e, errors.APIError):
        return e.code
    if isinstance(e, openai.APIStatusError):
        return e.status_code
    return None


def error_kind(e: BaseException | None) -> str:
    """Classify the final provider error (see LLMError.kind)."""
    if e is None:
        return "other"
    text = str(e).lower()
    status = _status(e)
    if status == 402 or any(m in text for m in _BILLING_MARKERS):
        return "credits"
    if status == 429:
        return "quota"
    if status in (498, 500, 502, 503, 504):
        return "busy"
    if status is not None:
        return "other"
    if isinstance(e, Exception) and (_is_timeout(e) or isinstance(e, openai.APIConnectionError)):
        return "busy"
    return "other"


def _is_retryable(e: Exception) -> bool:
    if isinstance(e, RuntimeError) and "is not set" in str(e):
        return False  # missing config: retrying won't help
    if error_kind(e) == "credits":
        return False  # 402 / credits used up: retrying cannot succeed
    status = _status(e)
    if status is not None and 400 <= status < 500:
        text = str(e).lower()
        if status == 429 and any(m in text for m in _DAILY_MARKERS):
            return False  # daily quota used up: retrying within seconds cannot succeed
        if status == 400 and any(m in text for m in _BAD_GENERATION_MARKERS):
            return True   # the model's output was invalid; a new sample usually fixes it
        return status in RETRYABLE_CLIENT_CODES
    return True  # server errors, network errors/timeouts, empty/invalid JSON


def _should_fallback(e: Exception) -> bool:
    """Only an overloaded or slow model justifies switching models. Never for billing
    errors: the fallback model uses the same billing account."""
    if error_kind(e) == "credits":
        return False
    status = _status(e)
    if status is not None:
        return status in FALLBACK_SERVER_CODES
    return _is_timeout(e)


def _is_timeout(e: Exception) -> bool:
    """SDKs may send requests with `httpx` or its fork `httpx2`; their timeout classes are
    unrelated, so match on the class hierarchy names instead of one import."""
    if isinstance(e, (httpx.TimeoutException, TimeoutError, openai.APITimeoutError)):
        return True
    return any(cls.__name__ in ("TimeoutException", "APITimeoutError") for cls in type(e).__mro__)


def _strip_code_fence(text: str) -> str:
    """Defensive: remove ```json ... ``` if the model wraps its output anyway."""
    m = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text, flags=re.DOTALL)
    return m.group(1) if m else text


# ================================================================ fake mode


def _fake_mode() -> bool:
    return get_settings().LLM_MODE == "fake"


def _fake(node: str, variant: str | None, produce: Callable[[], T]) -> T:
    """LLM_MODE=fake: deterministic output, a short delay like a real call, and an
    llm_calls row with provider/model 'fake' (never mixed into experiment data)."""
    start = time.perf_counter()
    _sleep(get_settings().FAKE_DELAY_S)
    try:
        result = produce()
    except Exception as e:  # noqa: BLE001
        _log_call(node, variant, "fake", fake_llm.FAKE_MODEL, start, _Usage(), ok=False, error=repr(e))
        raise LLMError(f"fake LLM call '{node}' failed: {e!r}") from e
    _log_call(node, variant, "fake", fake_llm.FAKE_MODEL, start, _Usage(), ok=True, error=None)
    return result


# ================================================================ logging


def _log_call(
    node: str,
    variant: str | None,
    provider: str,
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
        "provider": provider,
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
