"""Tests for the Budget Boss LINE link-challenge bridge.

The bot asks the Convex prod deployment for a short-lived, single-use code and
delivers it to the user privately. These tests pin the request contract
(shared secret in a header, never in the URL/body) and the failure paths.
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.services.line_link_service import issue_link_challenge  # noqa: E402


class _FakeResponse:
    def __init__(self, status_code: int, json_data: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._json = json_data if json_data is not None else {}
        self.text = text

    def json(self):
        return self._json


class _FakeClient:
    def __init__(self, response: _FakeResponse):
        self._response = response
        self.captured: dict | None = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url: str, headers: dict | None = None, json: dict | None = None):
        self.captured = {"url": url, "headers": headers, "json": json}
        return self._response


@pytest.fixture
def patch_settings(monkeypatch):
    settings = MagicMock()
    settings.budgetboss_convex_url = "https://steady-ox-280.convex.site/"
    settings.line_bot_link_secret = "shared-secret-value"
    import src.config as config_mod

    monkeypatch.setattr(config_mod, "settings", settings)
    return settings


async def test_issue_challenge_sends_secret_in_header_not_url(monkeypatch, patch_settings):
    client = _FakeClient(
        _FakeResponse(
            200,
            {
                "code": "BB-ABCD1234",
                "lineUserId": "U123",
                "expiresAt": 1893456000000,
            },
        )
    )
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: client)

    result = await issue_link_challenge("U123")

    assert result == {
        "success": True,
        "code": "BB-ABCD1234",
        "lineUserId": "U123",
        "expiresAt": 1893456000000,
    }
    assert client.captured["url"] == "https://steady-ox-280.convex.site/api/line/link-challenge"
    assert client.captured["headers"]["x-bot-secret"] == "shared-secret-value"
    assert "shared-secret-value" not in client.captured["url"]
    assert client.captured["json"] == {"lineUserId": "U123"}


async def test_issue_challenge_rejects_missing_configuration(monkeypatch):
    import src.config as config_mod

    class _Settings:
        budgetboss_convex_url = None
        line_bot_link_secret = None

    monkeypatch.setattr(config_mod, "settings", _Settings())

    result = await issue_link_challenge("U123")

    assert result["success"] is False
    assert "not configured" in result["error"]


async def test_issue_challenge_reports_unauthorized(monkeypatch, patch_settings):
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: _FakeClient(_FakeResponse(401)))

    result = await issue_link_challenge("U123")

    assert result["success"] is False
    assert "secret" in result["error"].lower() or "unauthorized" in result["error"].lower()


async def test_issue_challenge_reports_endpoint_not_deployed(monkeypatch, patch_settings):
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: _FakeClient(_FakeResponse(404)))

    result = await issue_link_challenge("U123")

    assert result["success"] is False
    assert "deploy" in result["error"].lower()


async def test_issue_challenge_rejects_malformed_success_payload(monkeypatch, patch_settings):
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **k: _FakeClient(_FakeResponse(200, {"code": ""})),
    )

    result = await issue_link_challenge("U123")

    assert result["success"] is False
