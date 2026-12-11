"""NVIDIA-hosted models (build.nvidia.com) through their OpenAI-compatible endpoint.

Same `LlmClient` contract as ClaudeClient. The endpoint can't enforce a JSON schema, so the schema
goes into the system prompt and the answer is checked against it here; a reply that doesn't match
is a failure (logged, EC-AI04), never a partial proposal.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import openai

from .llm import AiFailed, AiUnavailable, LlmFailure, LlmResult, schema_errors

BASE_URL = "https://integrate.api.nvidia.com/v1"
NOT_CONFIGURED = "AI is not configured: set NVIDIA_API_KEY, then restart the API"

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def extract_json(text: str) -> str:
    """The JSON object in a reply that may carry <think> blocks or a ```json fence."""
    text = _THINK.sub("", text).strip()
    fenced = _FENCE.match(text)
    if fenced:
        return fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if start != -1 and end > start else text


class NvidiaClient:
    def __init__(self, model: str, *, api_key: str | None, base_url: str = BASE_URL, sdk: Any = None):
        self.model = model
        self._api_key, self._base_url, self._sdk = api_key, base_url, sdk

    def _client(self) -> Any:
        if self._sdk is None:
            if not self._api_key:
                raise LlmFailure(AiUnavailable(NOT_CONFIGURED))
            self._sdk = openai.OpenAI(base_url=self._base_url, api_key=self._api_key, timeout=180.0)
        return self._sdk

    def complete_json(self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 16000) -> LlmResult:
        started = time.monotonic()

        def elapsed() -> int:
            return int((time.monotonic() - started) * 1000)

        instructions = (f"{system}\n\nReply with only one JSON object, no other text, matching this JSON schema. "
                        f"Every property is required; use null where the schema allows it.\n{json.dumps(schema)}")
        try:
            response = self._client().chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": instructions}, {"role": "user", "content": user}],
                temperature=0.6,
                top_p=0.95,
                max_tokens=max_tokens,
                extra_body={"chat_template_kwargs": {"enable_thinking": True}},
            )
        except LlmFailure:
            raise
        except (openai.AuthenticationError, openai.PermissionDeniedError) as exc:
            raise LlmFailure(AiUnavailable("NVIDIA rejected the API key: check NVIDIA_API_KEY"),
                             latency_ms=elapsed()) from exc
        except openai.RateLimitError as exc:
            raise LlmFailure(AiUnavailable("The AI service is busy (rate limited). Try again shortly."),
                             latency_ms=elapsed()) from exc
        except openai.APIStatusError as exc:
            raise LlmFailure(AiUnavailable(f"The AI service returned an error ({exc.status_code})."),
                             latency_ms=elapsed()) from exc
        except openai.APIConnectionError as exc:
            raise LlmFailure(AiUnavailable("Cannot reach the AI service. Check the network connection."),
                             latency_ms=elapsed()) from exc
        except openai.OpenAIError as exc:
            raise LlmFailure(AiUnavailable(f"The AI call failed: {exc}"), latency_ms=elapsed()) from exc

        choice = response.choices[0] if response.choices else None
        raw = (choice.message.content or "") if choice else ""
        usage = response.usage
        meta = dict(text=raw or None, model=response.model or self.model,
                    input_tokens=usage.prompt_tokens if usage else None,
                    output_tokens=usage.completion_tokens if usage else None, latency_ms=elapsed())
        if choice is not None and choice.finish_reason == "length":
            raise LlmFailure(AiFailed("The model's answer was cut off. Try a shorter note."), **meta)
        if not raw.strip():
            raise LlmFailure(AiFailed("The model returned an empty answer."), **meta)
        text = extract_json(raw)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LlmFailure(AiFailed("The model returned malformed JSON."), **meta) from exc
        problems = schema_errors(data, schema)
        if problems:
            raise LlmFailure(AiFailed(f"The model's answer did not match the expected format ({problems[0]})."),
                             **meta)
        return LlmResult(text=text, model=meta["model"], input_tokens=meta["input_tokens"],
                         output_tokens=meta["output_tokens"], latency_ms=meta["latency_ms"])
