"""The NVIDIA client wrapper, with a fake SDK (no network)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import openai
import pytest

from app.ai.llm import AiFailed, AiUnavailable, LlmFailure, nullable, obj
from app.ai.nvidia import NvidiaClient, extract_json
from app.ai.summary import SCHEMA as SUMMARY_SCHEMA

SCHEMA = obj({"ok": {"type": "boolean"}, "kind": {"type": "string", "enum": ["A", "B"]},
              "n": nullable({"type": "integer"})})


def _response(content: str, finish: str = "stop"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish)],
        model="nvidia/test", usage=SimpleNamespace(prompt_tokens=20, completion_tokens=5))


class FakeSdk:
    def __init__(self, result):
        self.result, self.kwargs = result, None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _call(result):
    sdk = FakeSdk(result)
    return NvidiaClient("nvidia/test", api_key="k", sdk=sdk).complete_json(system="S", user="U", schema=SCHEMA), sdk


def test_request_shape_and_result():
    result, sdk = _call(_response('<think>hmm</think>\n```json\n{"ok": true, "kind": "A", "n": null}\n```'))
    assert json.loads(result.text) == {"ok": True, "kind": "A", "n": None}
    assert (result.input_tokens, result.output_tokens, result.model) == (20, 5, "nvidia/test")
    system, user = sdk.kwargs["messages"]
    assert system["role"] == "system" and system["content"].startswith("S") and '"enum": ["A", "B"]' in system["content"]
    assert user == {"role": "user", "content": "U"}
    assert sdk.kwargs["extra_body"] == {"chat_template_kwargs": {"enable_thinking": True}}


@pytest.mark.parametrize("content, message", [
    ('{"ok": true, "kind": "C", "n": null}', "expected format"),  # bad enum value
    ('{"ok": true, "kind": "A"}', "expected format"),  # missing field
    ("I think the answer is yes", "malformed JSON"),
    ("", "empty"),
])
def test_unusable_answers_fail(content, message):
    with pytest.raises(LlmFailure) as info:
        _call(_response(content))
    assert isinstance(info.value.error, AiFailed) and message in info.value.error.message


def test_cut_off_answer():
    with pytest.raises(LlmFailure) as info:
        _call(_response('{"ok": tr', finish="length"))
    assert "cut off" in info.value.error.message and info.value.input_tokens == 20


def test_missing_key_is_unavailable():
    with pytest.raises(LlmFailure) as info:
        NvidiaClient("m", api_key=None).complete_json(system="", user="", schema=SCHEMA)
    assert isinstance(info.value.error, AiUnavailable) and "NVIDIA_API_KEY" in info.value.error.message


@pytest.mark.parametrize("cls, code", [(openai.AuthenticationError, 401), (openai.RateLimitError, 429),
                                       (openai.InternalServerError, 500)])
def test_service_errors_become_unavailable(cls, code):
    req = httpx.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")
    with pytest.raises(LlmFailure) as info:
        _call(cls("boom", response=httpx.Response(code, request=req), body=None))
    assert isinstance(info.value.error, AiUnavailable)


def test_extract_json_and_real_schema():
    assert extract_json('Sure! {"a": 1} hope that helps') == '{"a": 1}'
    good = {"headline": "h", "what_happened": [], "current_plan": [],
            "next_best_actions": [{"action": "a", "why": "w", "kind": "OTHER", "line_no": None}]}
    _, sdk = None, FakeSdk(_response(json.dumps(good)))
    NvidiaClient("m", api_key="k", sdk=sdk).complete_json(system="", user="", schema=SUMMARY_SCHEMA)
