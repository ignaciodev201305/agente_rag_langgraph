"""Contrato live por modelo (cuesta plata): tool calling y salida estructurada."""

import pytest
from langchain.tools import tool

from integrations.models import build_chat_model, build_model_whitelist
from schemas import DocumentModel
from settings import Settings

pytestmark = pytest.mark.live


@tool
def sumar(a: int, b: int) -> int:
    """Suma dos números enteros."""
    return a + b


# Se parametriza por nombre de ajuste: Settings no puede leerse al recolectar tests.
SETTING_NAMES = ["fast_model", "deep_model"]


def _model_id(settings: Settings, setting_name: str) -> str:
    model_id = getattr(settings, setting_name)
    assert model_id in build_model_whitelist(settings)
    return model_id


@pytest.mark.parametrize("setting_name", SETTING_NAMES)
async def test_tool_calling(setting_name: str, live_settings: Settings):
    model = build_chat_model(live_settings, _model_id(live_settings, setting_name)).bind_tools(
        [sumar]
    )
    msg = await model.ainvoke("Usá la tool sumar para calcular 2 + 3.")
    assert msg.tool_calls


@pytest.mark.parametrize("setting_name", SETTING_NAMES)
async def test_structured_output(setting_name: str, live_settings: Settings):
    chat = build_chat_model(live_settings, _model_id(live_settings, setting_name))
    model = chat.with_structured_output(DocumentModel)
    result = await model.ainvoke("Armá un informe breve sobre el café, con una sección.")
    assert isinstance(DocumentModel.model_validate(result), DocumentModel)
