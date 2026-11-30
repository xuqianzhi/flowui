"""OpenAI text: Chat Completions, optionally with a JSON-schema answer.

``TextModel`` is the small interface the rest of the backend uses (the
text job generator and AI edits); ``OpenAITextModel`` implements it
over ``POST /chat/completions``. Reference images go along as data URLs
(compressed like every reference, see ``RefFile.load``).
"""

from __future__ import annotations

from typing import Any, Protocol

import httpx

from ..billing import costs
from ..contract import MediaKind
from ..domain.workflow import OutputSpec, W, image_label
from .base import (
    GenerationRequest,
    GenerationResult,
    ProviderError,
    RefPayload,
    label_mentions,
)
from .billing_safety import openai_post


class TextModel(Protocol):
    async def complete(
        self,
        system: str,
        messages: list[dict[str, str]],
        spec: OutputSpec | None = None,
        images: list[RefPayload] | None = None,
        model: str = "",
    ) -> str:
        """The model's answer. `messages` alternate {"role": "user" |
        "assistant", "content": text}, ending with the user's; images go
        with the first user message. With a schema, the answer is its JSON.
        `model` is a catalog ID ("": the default)."""
        ...


class OpenAITextModel:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout_s: float,
        transport: httpx.AsyncBaseTransport | None = None,
        backoff_s: float = 2,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._model = model
        self._timeout = httpx.Timeout(timeout_s, connect=15)
        self._transport = transport
        self._backoff_s = backoff_s

    async def complete(
        self,
        system: str,
        messages: list[dict[str, str]],
        spec: OutputSpec | None = None,
        images: list[RefPayload] | None = None,
        model: str = "",
    ) -> str:
        if not self._api_key:
            raise ProviderError("OPENAI_API_KEY is not set on the backend")
        chat: list[dict[str, Any]] = [{"role": "system", "content": system}]
        attached = False
        for message in messages:
            content: Any = message["content"]
            if images and not attached and message["role"] == "user":
                content = [{"type": "text", "text": content}] + [
                    {
                        "type": "image_url",
                        "image_url": {"url": p.data_url()},
                    }
                    for p in images
                ]
                attached = True
            chat.append({"role": message["role"], "content": content})
        body: dict[str, Any] = {"model": model or self._model, "messages": chat}
        if spec is not None and spec.schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": spec.name, "strict": True, "schema": spec.schema},
            }
        # Not paying twice (billing_safety.py): never resent once it may have
        # arrived. No resume or cancel (OpenAI documents neither for chat
        # completions); no lookup, which would need ``store: true``.
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            response = await openai_post(
                client,
                f"{self._base_url}/chat/completions",
                self._api_key,
                self._backoff_s,
                json=body,
            )
        try:
            answer = response.json()
            costs.report_tokens(body["model"], answer.get("usage"))
            message = answer["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("OpenAI returned no answer") from exc
        if message.get("refusal"):
            raise ProviderError(f"OpenAI refused: {message['refusal']}")
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("OpenAI returned an empty answer")
        return content


class TextGenerator:
    """Runs text jobs: the job's system prompt and prompt, its format."""

    def __init__(self, model: TextModel) -> None:
        self._model = model

    async def run(self, request: GenerationRequest) -> GenerationResult:
        files = [f for f in request.files if f.kind == MediaKind.image]
        images = [f.load() for f in files]
        prompt = label_mentions(request.prompt, files, lambda n: image_label(n, request.prompt))
        answer = await self._model.complete(
            request.system or W["plain"],
            [{"role": "user", "content": prompt}],
            None,
            images,
            request.params.model,
        )
        return GenerationResult(kind=MediaKind.text, text=answer.strip())
