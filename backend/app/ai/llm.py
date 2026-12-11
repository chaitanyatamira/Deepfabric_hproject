"""The one place that talks to the model (RULES 11).

Everything else depends on the small `LlmClient` protocol, so tests use a fake and the
features never touch the SDK directly.

The model returns JSON that must match a schema (structured outputs). It never sees the
database or performs actions: the features hand it facts and validate what comes back.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Protocol

import anthropic

from app.services.errors import DomainError

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AiUnavailable(DomainError):
    """The AI service can't be reached or isn't configured. The rest of the app keeps working."""

    status = 503
    code = "ai_unavailable"


class AiFailed(DomainError):
    """The model answered, but not with something we can use (declined, cut off, malformed)."""

    status = 502
    code = "ai_failed"


@dataclass(frozen=True)
class LlmResult:
    text: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int


class LlmFailure(Exception):
    """A failed call, with what is known about it, so the caller can log it before re-raising."""

    def __init__(self, error: DomainError, *, text: str | None = None, model: str | None = None,
                 input_tokens: int | None = None, output_tokens: int | None = None, latency_ms: int = 0):
        super().__init__(error.message)
        self.error = error
        self.text, self.model = text, model
        self.input_tokens, self.output_tokens, self.latency_ms = input_tokens, output_tokens, latency_ms


class LlmClient(Protocol):
    model: str

    def complete_json(self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 16000) -> LlmResult:
        """Return text that is valid JSON for `schema`, or raise LlmFailure."""
        ...


class ClaudeClient:
    """Claude via the official SDK.

    Credentials come from the environment the way the SDK resolves them: ANTHROPIC_API_KEY, or a
    profile from `ant auth login`. The client is created lazily, so the app starts without them.
    """

    def __init__(self, model: str, effort: str, *, sdk: Any = None):
        self.model = model
        self.effort = effort
        self._sdk = sdk

    def _client(self) -> Any:
        if self._sdk is None:
            try:
                self._sdk = anthropic.Anthropic(timeout=120.0)
            except anthropic.AnthropicError as exc:
                raise LlmFailure(AiUnavailable(
                    "AI is not configured: set ANTHROPIC_API_KEY or run `ant auth login`, then restart the API"
                )) from exc
        return self._sdk

    def complete_json(self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 16000) -> LlmResult:
        started = time.monotonic()

        def elapsed() -> int:
            return int((time.monotonic() - started) * 1000)

        try:
            response = self._client().beta.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
                # If the model declines for policy reasons, the API retries on its default fallback model.
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except LlmFailure:
            raise
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise LlmFailure(AiUnavailable(
                "AI credentials were rejected: check ANTHROPIC_API_KEY or run `ant auth login`"
            ), latency_ms=elapsed()) from exc
        except anthropic.RateLimitError as exc:
            raise LlmFailure(AiUnavailable("The AI service is busy (rate limited). Try again shortly."),
                             latency_ms=elapsed()) from exc
        except anthropic.APIStatusError as exc:
            raise LlmFailure(AiUnavailable(f"The AI service returned an error ({exc.status_code})."),
                             latency_ms=elapsed()) from exc
        except anthropic.APIConnectionError as exc:
            raise LlmFailure(AiUnavailable("Cannot reach the AI service. Check the network connection."),
                             latency_ms=elapsed()) from exc
        except anthropic.AnthropicError as exc:
            raise LlmFailure(AiUnavailable(f"The AI call failed: {exc}"), latency_ms=elapsed()) from exc
        except TypeError as exc:
            # No API key and no `ant auth login` profile: the SDK finds this out when building the request.
            if "authentication method" not in str(exc):
                raise
            raise LlmFailure(AiUnavailable(
                "AI is not configured: set ANTHROPIC_API_KEY or run `ant auth login`, then restart the API"
            ), latency_ms=elapsed()) from exc

        text = "".join(b.text for b in response.content if b.type == "text")
        usage = response.usage
        meta = dict(text=text or None, model=response.model, input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens, latency_ms=elapsed())
        if response.stop_reason == "refusal":
            raise LlmFailure(AiFailed("The model declined this request."), **meta)
        if response.stop_reason == "max_tokens":
            raise LlmFailure(AiFailed("The model's answer was cut off. Try a shorter note."), **meta)
        if not text:
            raise LlmFailure(AiFailed("The model returned an empty answer."), **meta)
        return LlmResult(text=text, model=response.model, input_tokens=usage.input_tokens,
                         output_tokens=usage.output_tokens, latency_ms=elapsed())


def parse_json(result: LlmResult) -> Any:
    """Structured outputs should guarantee valid JSON; anything else is a failure we log (EC-AI04)."""
    try:
        return json.loads(result.text)
    except json.JSONDecodeError as exc:
        raise LlmFailure(AiFailed("The model returned malformed JSON."), text=result.text, model=result.model,
                         input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                         latency_ms=result.latency_ms) from exc


def nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


def obj(properties: dict[str, Any]) -> dict[str, Any]:
    """A strict object: every property required, nothing extra (what structured outputs expects)."""
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def schema_errors(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Check a value against the small JSON-schema subset used here (object, array, scalar types, enum, anyOf).

    Needed for providers that can't enforce a schema themselves: their answer is checked before use.
    """
    if "anyOf" in schema:
        options = [schema_errors(value, s, path) for s in schema["anyOf"]]
        return [] if any(not o for o in options) else options[0]
    kind = schema.get("type")
    checks = {
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "null": lambda v: v is None,
    }
    if kind in checks and not checks[kind](value):
        return [f"{path}: expected {kind}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{path}: {value!r} is not one of {schema['enum']}"]
    errors: list[str] = []
    if kind == "object":
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: missing")
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                errors += schema_errors(value[key], sub, f"{path}.{key}")
    elif kind == "array":
        for i, item in enumerate(value):
            errors += schema_errors(item, schema.get("items", {}), f"{path}[{i}]")
    return errors
