"""Tests for the token service (login parsing + error classification)."""

import json

import pytest

from kariyahesab_integration.client import token as token_service
from kariyahesab_integration.client.exceptions import PermanentError, TransientError


class _FakeResp:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return json.loads(self.text)


def _patch_post(monkeypatch, resp=None, exc=None):
    def fake_post(url, json=None, headers=None, timeout=None):
        if exc:
            raise exc
        return resp
    monkeypatch.setattr(token_service.requests, "post", fake_post)


def test_token_success_object(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(200, {"error": False, "data": {"token": "T123", "refreshToken": "R"}}))
    out = token_service.request_token("https://x", "u", "p")
    assert out["token"] == "T123"
    assert out["refresh_token"] == "R"


def test_token_success_list(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(200, {"error": False, "data": [{"token": "T9"}]}))
    assert token_service.request_token("https://x", "u", "p")["token"] == "T9"


def test_token_error_true_is_permanent(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(200, {"error": True, "message": "bad creds", "data": None}))
    with pytest.raises(PermanentError):
        token_service.request_token("https://x", "u", "p")


def test_token_401_is_permanent(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(401, "unauthorized"))
    with pytest.raises(PermanentError):
        token_service.request_token("https://x", "u", "p")


def test_token_500_is_transient(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(503, "down"))
    with pytest.raises(TransientError):
        token_service.request_token("https://x", "u", "p")


def test_economic_code_included(monkeypatch):
    captured = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured.update(json)
        return _FakeResp(200, {"error": False, "data": {"token": "T"}})

    monkeypatch.setattr(token_service.requests, "post", fake_post)
    token_service.request_token("https://x", "u", "p", economic_code="EC1")
    assert captured["EconomicCode"] == "EC1"
    assert captured["UserName"] == "u" and captured["Password"] == "p"


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-q"]))
