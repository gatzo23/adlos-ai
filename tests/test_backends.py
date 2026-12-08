"""Unit tests for Ollama and OpenAI-compatible LLM backends."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from adlos_ai.backends.base import BackendError, ChatMessage, ImageAttachment
from adlos_ai.backends.ollama import OllamaBackend
from adlos_ai.backends.openai_compat import OpenAICompatBackend


@pytest.mark.asyncio
@respx.mock
async def test_ollama_chat_and_vision_and_list_models() -> None:
    chat_route = respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": "That is a cat."}},
        )
    )
    respx.get("http://localhost:11434/api/tags").mock(
        return_value=httpx.Response(
            200,
            json={"models": [{"name": "llama3.2"}, {"name": "gemma3:4b"}]},
        )
    )

    backend = OllamaBackend("http://localhost:11434")
    try:
        models = await backend.list_models()
        assert models == ["gemma3:4b", "llama3.2"]

        img = ImageAttachment(data=b"\x89PNG\r\n\x1a\nfake", mime_type="image/png")
        reply = await backend.chat(
            "llama3.2-vision",
            [
                ChatMessage(role="system", content="Be concise."),
                ChatMessage(role="user", content="What is this?", images=[img]),
            ],
        )
        assert reply == "That is a cat."
        sent_body = json.loads(chat_route.calls[0].request.content)
        assert sent_body["model"] == "llama3.2-vision"
        assert sent_body["stream"] is False
        assert sent_body["messages"][1]["images"] == [img.base64_str]
    finally:
        await backend.close()


@pytest.mark.asyncio
@respx.mock
async def test_openai_compat_chat_vision_and_list_models() -> None:
    chat_route = respx.post("http://localhost:1234/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"role": "assistant", "content": "Hello from LM Studio!"}}
                ]
            },
        )
    )
    respx.get("http://localhost:1234/v1/models").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"id": "qwen2.5-vl-7b"}, {"id": "mistral-7b"}]},
        )
    )

    backend = OpenAICompatBackend("http://localhost:1234/v1", api_key="test-key")
    try:
        models = await backend.list_models()
        assert models == ["mistral-7b", "qwen2.5-vl-7b"]

        img = ImageAttachment(data=b"\xff\xd8\xffjpeg", mime_type="image/jpeg")
        reply = await backend.chat(
            "qwen2.5-vl-7b",
            [ChatMessage(role="user", content="Describe", images=[img])],
        )
        assert reply == "Hello from LM Studio!"
        req = chat_route.calls[0].request
        assert req.headers["Authorization"] == "Bearer test-key"
        body = json.loads(req.content)
        content_parts = body["messages"][0]["content"]
        assert content_parts[0] == {"type": "text", "text": "Describe"}
        assert content_parts[1]["type"] == "image_url"
        assert content_parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    finally:
        await backend.close()


@pytest.mark.asyncio
@respx.mock
async def test_backend_raises_on_http_error() -> None:
    respx.post("http://localhost:11434/api/chat").mock(return_value=httpx.Response(500))
    backend = OllamaBackend("http://localhost:11434")
    try:
        with pytest.raises(BackendError):
            await backend.chat("llama3.2", [ChatMessage(role="user", content="hi")])
    finally:
        await backend.close()
