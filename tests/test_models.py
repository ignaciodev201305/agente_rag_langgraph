"""Tests de la whitelist, la construcción de modelos y el costo (sin red)."""

import pytest
from langchain_openai import ChatOpenAI

from integrations.models import (
    build_chat_model,
    build_embeddings,
    build_model_whitelist,
    estimate_cost_usd,
)
from settings import get_settings


def test_whitelist_has_both_models():
    settings = get_settings()
    wl = build_model_whitelist(settings)
    assert set(wl) == {settings.fast_model, settings.deep_model}
    assert all(spec.supports_tools for spec in wl.values())


def test_build_chat_model_rejects_unknown():
    with pytest.raises(ValueError):
        build_chat_model(get_settings(), "otro/modelo")


def test_build_chat_model_uses_openrouter():
    settings = get_settings()
    model = build_chat_model(settings, settings.fast_model)
    assert isinstance(model, ChatOpenAI)
    assert model.model_name == settings.fast_model
    assert model.openai_api_base == settings.openrouter_base_url
    assert not model.use_responses_api
    assert model.temperature == 0
    assert model.stream_usage is True


def test_build_embeddings():
    settings = get_settings()
    emb = build_embeddings(settings)
    assert emb.model == settings.embedding_model
    assert emb.openai_api_base == settings.openrouter_base_url
    assert emb.check_embedding_ctx_length is False


def test_estimate_cost():
    settings = get_settings()
    spec = build_model_whitelist(settings)[settings.fast_model]
    assert estimate_cost_usd(spec, 1_000_000, 1_000_000) == pytest.approx(0.60)
    assert estimate_cost_usd(spec, 0, 0) == 0
