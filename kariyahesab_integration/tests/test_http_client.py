"""Transport-layer tests with a stubbed `requests` (no network, no Frappe)."""

import json

from kariyahesab_integration.client import http_client
from kariyahesab_integration.client.http_client import ClientConfig, KisanClient


class _Resp:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self.text = json.dumps(body if body is not None else {})


def _success_envelope(**row):
    base = {"status": 3, "uniqueId": "u1", "trakingId": "t1",
            "taxSerialNumber": "A" * 22, "description": "", "title": ""}
    base.update(row)
    return {"error": False, "message": None, "data": [base]}


def _client(monkeypatch, post):
    calls = []

    def recording_post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers})
        return post(url, json)

    monkeypatch.setattr(http_client.requests, "post", recording_post)
    client = KisanClient(ClientConfig(base_url="https://x.test"),
                         token_provider=lambda force: "tok",
                         sleep=lambda s: None)
    return client, calls


def test_submit_sends_is_update_in_body_not_header(monkeypatch):
    client, calls = _client(monkeypatch, lambda url, body: _Resp(200, _success_envelope()))
    client.submit_invoice({"invoiceNumber": "SINV-1"}, is_update=True)
    call = calls[-1]
    assert call["json"][0]["isUpdate"] is True
    assert "IsUpdate" not in (call["headers"] or {})
    # and a plain registration stays isUpdate=false
    client.submit_invoice({"invoiceNumber": "SINV-2"})
    assert calls[-1]["json"][0]["isUpdate"] is False


def test_submit_body_is_single_element_array_with_bearer(monkeypatch):
    client, calls = _client(monkeypatch, lambda url, body: _Resp(200, _success_envelope()))
    result = client.submit_invoice({"invoiceNumber": "SINV-1"})
    call = calls[-1]
    assert isinstance(call["json"], list) and len(call["json"]) == 1
    assert call["headers"]["Authorization"] == "Bearer tok"
    assert result.parsed.success and result.parsed.invoice_number == "A" * 22


def test_delete_posts_unique_id_array_to_trailing_slash_endpoint(monkeypatch):
    client, calls = _client(monkeypatch, lambda url, body: _Resp(200, {"error": False, "data": [
        {"status": 3, "uniqueId": "u1", "description": "deleted"}]}))
    envelope = client.delete_by_unique_id(["u1"])
    assert calls[-1]["url"].endswith("/DeleteByUniqueId/")
    assert calls[-1]["json"] == ["u1"]
    assert envelope["data"][0]["status"] == 3


def test_commodity_registration_posts_rows(monkeypatch):
    client, calls = _client(monkeypatch, lambda url, body: _Resp(200, {"error": False, "data": []}))
    rows = [{"stuffCode": "1" * 13, "commodityCode": "C1", "stuffTitle": "x", "title": "x"}]
    client.register_commodities(rows)
    assert calls[-1]["url"].endswith("/CommodityServiceExternalService")
    assert calls[-1]["json"] == rows


if __name__ == "__main__":
    import sys

    import pytest
    sys.exit(pytest.main([__file__, "-q"]))
