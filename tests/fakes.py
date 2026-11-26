"""Modelos de chat falsos con tool calling para tests de agentes (sin red)."""

import json
import re
from collections.abc import Iterator
from typing import Any

import httpx
import openai
from langchain_core.language_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk, ChatResult


class FakeToolChatModel(GenericFakeChatModel):
    """Fake que acepta `bind_tools` y registra los mensajes que recibe en cada llamada."""

    received: list[list[BaseMessage]] = []

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FakeToolChatModel":
        """Devuelve el mismo modelo: las tool calls ya vienen en las respuestas."""
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.received.append(list(messages))
        return super()._generate(messages, *args, **kwargs)

    def _stream(self, messages: list[BaseMessage], *args: Any, **kwargs: Any):
        """Streamea el texto por palabras; las tool calls y el usage van en el último chunk.

        El fake base descarta las tool calls (y falla) cuando el contenido está vacío.
        """
        message = self._generate(messages, *args, **kwargs).generations[0].message
        pieces = [p for p in re.split(r"(\s)", message.text) if p]
        for piece in pieces:
            yield ChatGenerationChunk(message=AIMessageChunk(content=piece))
        yield ChatGenerationChunk(
            message=AIMessageChunk(
                content="",
                tool_call_chunks=[
                    {"name": c["name"], "args": json.dumps(c["args"]), "id": c["id"], "index": i}
                    for i, c in enumerate(message.tool_calls)
                ],
                usage_metadata=message.usage_metadata,
                chunk_position="last",
            )
        )


class FailingChatModel(FakeToolChatModel):
    """Fake cuyo modelo siempre lanza un error de proveedor (timeout)."""

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        raise openai.APITimeoutError(request=httpx.Request("POST", "http://fake"))


class RaisingChatModel(FakeToolChatModel):
    """Fake que lanza la excepción indicada en `error`."""

    error: Any = None

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        raise self.error


def make_model(responses: list[AIMessage]) -> FakeToolChatModel:
    """Crea un fake que devuelve las respuestas en orden."""
    it: Iterator[AIMessage] = iter(responses)
    return FakeToolChatModel(messages=it, received=[])


def tool_call_message(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    """AIMessage que pide una tool, con usage_metadata."""
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
        usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
    )


def text_message(text: str) -> AIMessage:
    """AIMessage de texto final, con usage_metadata."""
    return AIMessage(
        content=text,
        usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
    )
