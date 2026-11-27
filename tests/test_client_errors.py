"""Client error handling when the Lumina API is not running."""

from __future__ import annotations

import httpx
import pytest

from lumina_studio_mcp.client import (
    LuminaAPIError,
    LuminaClient,
    resolve_base_url,
)


def test_resolve_base_url_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LUMINA_API_BASE_URL", raising=False)
    monkeypatch.delenv("LUMINA_API_HOST", raising=False)
    monkeypatch.delenv("LUMINA_HOST", raising=False)
    monkeypatch.delenv("LUMINA_API_PORT", raising=False)
    assert resolve_base_url() == "http://127.0.0.1:8000"


def test_resolve_base_url_rewrites_wildcard_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LUMINA_API_BASE_URL", raising=False)
    monkeypatch.setenv("LUMINA_API_HOST", "0.0.0.0")
    monkeypatch.setenv("LUMINA_API_PORT", "8000")
    assert resolve_base_url() == "http://127.0.0.1:8000"


def test_health_when_server_down_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUMINA_API_BASE_URL", "http://127.0.0.1:9")
    client = LuminaClient()
    try:
        with pytest.raises(LuminaAPIError) as exc:
            client.health()
    finally:
        client.close()
    message = str(exc.value)
    assert "python api_server.py" in message
    assert "http://127.0.0.1:9" in message


def test_missing_local_file() -> None:
    client = LuminaClient()
    try:
        with pytest.raises(LuminaAPIError, match="本地文件不存在"):
            client.upload_lut("/tmp/this-lut-does-not-exist-xyz.npy")
    finally:
        client.close()


def test_http_error_includes_detail(respx_mock=None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"detail": "legacy_single requires lut_name"})

    transport = httpx.MockTransport(handler)
    client = LuminaClient()
    client.close()
    client._client = httpx.Client(base_url="http://127.0.0.1:8000", transport=transport)
    try:
        with pytest.raises(LuminaAPIError) as exc:
            client.list_luts()
        assert exc.value.status_code == 422
        assert "legacy_single requires lut_name" in str(exc.value)
    finally:
        client.close()
