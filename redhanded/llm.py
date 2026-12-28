"""Talks to a language model through the OpenAI chat format.

llama.cpp, Ollama, vLLM, OpenAI and Anthropic all offer this format, so one
small client is enough.
"""

import json
import os
import time
from dataclasses import dataclass, field

import httpx


class TooLong(RuntimeError):
    """The conversation doesn't fit into the model any more."""


@dataclass
class Reply:
    text: str
    thinking: str
    calls: list[dict]  # [{"id", "name", "args"}]; args is None if it wasn't valid JSON
    message: dict  # the raw message, to be sent back as history
    prompt_tokens: int = 0
    new_tokens: int = 0


@dataclass
class Model:
    url: str = field(default_factory=lambda: os.environ.get("REDHANDED_URL", "http://localhost:11434/v1"))
    name: str = field(default_factory=lambda: os.environ.get("REDHANDED_MODEL", "qwen3.5:9b"))
    key: str = field(default_factory=lambda: os.environ.get("REDHANDED_KEY", "none"))
    temperature: float = 0.6
    max_tokens: int = 6000
    extra: dict = field(default_factory=dict)  # further fields for the request body
    timeout: float = 1800

    def ask(self, messages: list[dict], tools: list[dict] = (), **changes) -> Reply:
        body = {
            "model": self.name,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            **self.extra,
            **changes,
        }
        if tools:
            body["tools"] = list(tools)
        data = self._post(body)
        message = data["choices"][0]["message"]
        usage = data.get("usage") or {}
        return Reply(
            text=(message.get("content") or "").strip(),
            thinking=(message.get("reasoning_content") or "").strip(),
            calls=[_read_call(call) for call in message.get("tool_calls") or []],
            # Some servers refuse a message without `content`, which happens when the model only thought.
            message={"content": ""} | {k: v for k, v in message.items() if v},
            prompt_tokens=usage.get("prompt_tokens", 0),
            new_tokens=usage.get("completion_tokens", 0),
        )

    def _post(self, body: dict, tries: int = 4) -> dict:
        for attempt in range(tries):
            try:
                answer = httpx.post(
                    f"{self.url.rstrip('/')}/chat/completions",
                    json=body,
                    headers={"Authorization": f"Bearer {self.key}"},
                    timeout=self.timeout,
                )
                if answer.status_code == 429 or answer.status_code >= 500:
                    raise httpx.HTTPStatusError(answer.text[:500], request=answer.request, response=answer)
                if answer.status_code in (400, 413) and "context" in answer.text:
                    raise TooLong(f"The conversation is too long for the model: {answer.text[:500]}")
                if answer.is_error:
                    raise RuntimeError(f"The model refused the request: {answer.text[:500]}")
                return answer.json()
            except httpx.HTTPError as error:
                if attempt == tries - 1 and "parse tool call" in str(error):
                    # llama.cpp says this when the model ran out of space in the middle of a command.
                    raise TooLong(str(error)) from error
                if attempt == tries - 1:
                    raise RuntimeError(f"The model at {self.url} doesn't answer: {error}") from error
                time.sleep(2**attempt)


def _read_call(call: dict) -> dict:
    function = call["function"]
    try:
        args = json.loads(function.get("arguments") or "{}")
    except json.JSONDecodeError:
        args = None
    return {"id": call.get("id", ""), "name": function["name"], "args": args if isinstance(args, dict) else None}
