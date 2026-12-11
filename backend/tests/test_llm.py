"""The Claude client wrapper, with a fake SDK object (no network)."""
from __future__ import annotations

from types import SimpleNamespace

import anthropic
import httpx
import pytest

from app.ai.llm import AiFailed, AiUnavailable, ClaudeClient, LlmFailure, obj, parse_json


def _response(text: str = '{"ok": true}', stop_reason: str = "end_turn"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking="..."), SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason, model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=12, output_tokens=3),
    )


class FakeSdk:
    def __init__(self, result):
        self.result, self.kwargs = result, None
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


SCHEMA = obj({"ok": {"type": "boolean"}})


def test_request_shape_and_result():
    sdk = FakeSdk(_response())
    result = ClaudeClient("claude-opus-5-5", "medium", sdk=sdk).complete_json(system="S", user="U", schema=SCHEMA)
    assert parse_json(result) == {"ok": True}
    assert (result.input_tokens, result.output_tokens, result.model) == (12, 3, "claude-opus-5-5")
    kw = sdk.kwargs
    assert kw["model"] == "claude-opus-5-5" and kw["system"] == "S"
    assert kw["messages"] == [{"role": "user", "content": "U"}]
    assert kw["output_config"] == {"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert "thinking" not in kw and "temperature" not in kw


@pytest.mark.parametrize("stop, message", [("refusal", "declined"), ("max_tokens", "cut off")])
def test_unusable_answers_fail_with_details(stop, message):
    with pytest.raises(LlmFailure) as info:
        ClaudeClient("m", "low", sdk=FakeSdk(_response(stop_reason=stop))).complete_json(
            system="", user="", schema=SCHEMA)
    assert isinstance(info.value.error, AiFailed) and message in info.value.error.message
    assert info.value.input_tokens == 12  # still logged


def _status_error(cls, code):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx.Response(code, request=req), body=None)


@pytest.mark.parametrize("exc", [
    _status_error(anthropic.AuthenticationError, 401),
    _status_error(anthropic.RateLimitError, 429),
    _status_error(anthropic.InternalServerError, 500),
    anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com")),
])
def test_service_errors_become_unavailable(exc):
    with pytest.raises(LlmFailure) as info:
        ClaudeClient("m", "low", sdk=FakeSdk(exc)).complete_json(system="", user="", schema=SCHEMA)
    assert isinstance(info.value.error, AiUnavailable) and info.value.error.status == 503


def test_malformed_json():
    result = ClaudeClient("m", "low", sdk=FakeSdk(_response("{nope"))).complete_json(system="", user="", schema=SCHEMA)
    with pytest.raises(LlmFailure) as info:
        parse_json(result)
    assert isinstance(info.value.error, AiFailed) and info.value.text == "{nope"


def test_missing_credentials_become_unavailable(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", "/nonexistent-claude-config")
    with pytest.raises(LlmFailure) as info:
        ClaudeClient("claude-opus-5-5", "low").complete_json(system="", user="", schema=SCHEMA)
    assert isinstance(info.value.error, AiUnavailable) and "ant auth login" in info.value.error.message
