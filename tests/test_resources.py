"""Tests del lifespan: recursos inyectables."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.api.main import Resources, create_app
from app.settings import get_settings


def test_lifespan_uses_injected_resources():
    res = Resources(
        embeddings=SimpleNamespace(),
        store=SimpleNamespace(),
        tavily=SimpleNamespace(),
        whitelist={},
    )
    with TestClient(create_app(get_settings(), resources=res)) as client:
        assert client.get("/health").status_code == 200
        assert client.app.state.store is res.store
        assert client.app.state.tavily is res.tavily


def test_lifespan_closes_tavily_on_shutdown():
    tavily = SimpleNamespace(close=AsyncMock())
    res = Resources(
        embeddings=SimpleNamespace(), store=SimpleNamespace(), tavily=tavily, whitelist={}
    )
    with TestClient(create_app(get_settings(), resources=res)):
        tavily.close.assert_not_awaited()
    tavily.close.assert_awaited_once()


def test_tavily_closed_when_startup_fails(monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("falla el arranque")

    monkeypatch.setattr("app.api.main.build_fast_agent", boom)
    tavily = SimpleNamespace(close=AsyncMock())
    res = Resources(
        embeddings=SimpleNamespace(), store=SimpleNamespace(), tavily=tavily, whitelist={}
    )
    with pytest.raises(RuntimeError, match="falla el arranque"):
        with TestClient(create_app(get_settings(), resources=res)):
            pass
    tavily.close.assert_awaited_once()
