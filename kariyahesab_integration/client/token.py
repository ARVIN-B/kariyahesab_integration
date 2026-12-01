"""Token service for the Kisan / mizeOnline API.

Auth model (see ../../KISAN_API.md §2):
  POST [base_url]/identity/api/ServiceToken
       body: {"UserName": ..., "Password": ..., "EconomicCode": ... (optional)}
       header: content-type: application/json;charset=utf-8
  returns the standard Result envelope; data.token is the JWT, valid for ~10 minutes.

Every other endpoint takes header  Authorization: Bearer {token}.

We cache the token on `KariyaHesab Settings` (cached_token + token_expiry) so concurrent
workers in a batch reuse one token instead of logging in per invoice. The cache is refreshed
when missing or within a safety margin of expiry.
"""

from __future__ import annotations

import requests

from .exceptions import PermanentError, TransientError

TOKEN_PATH = "/identity/api/ServiceToken"
# The doc says tokens last 10 minutes. Refresh a minute early to avoid mid-call expiry.
TOKEN_TTL_SECONDS = 10 * 60
TOKEN_SAFETY_MARGIN_SECONDS = 60


def request_token(base_url: str, username: str, password: str, economic_code: str = None,
                  timeout: int = 30) -> dict:
    """Call ServiceToken and return {"token", "refresh_token"}. Raises on failure.

    Network/5xx -> TransientError (caller may retry); bad credentials/4xx -> PermanentError.
    """
    url = base_url.rstrip("/") + TOKEN_PATH
    body = {"UserName": username, "Password": password}
    if economic_code:
        body["EconomicCode"] = economic_code

    try:
        resp = requests.post(
            url, json=body,
            headers={"content-type": "application/json;charset=utf-8"},
            timeout=timeout,
        )
    except (requests.Timeout, requests.ConnectionError) as e:
        raise TransientError(f"Network error contacting ServiceToken: {e}") from e

    if resp.status_code >= 500:
        raise TransientError(
            f"ServiceToken server error (HTTP {resp.status_code})",
            http_status=resp.status_code, response_body=resp.text,
        )
    if resp.status_code >= 400:
        raise PermanentError(
            f"ServiceToken rejected the request (HTTP {resp.status_code}): {resp.text[:300]}",
            http_status=resp.status_code, response_body=resp.text,
        )

    try:
        payload = resp.json()
    except ValueError as e:
        raise PermanentError(f"ServiceToken returned non-JSON: {resp.text[:300]}") from e

    if payload.get("error"):
        raise PermanentError(payload.get("message") or "ServiceToken returned error=true",
                             response_body=resp.text)

    data = payload.get("data") or {}
    # data may be an object {token, refreshToken} (sample client) — be tolerant of a list too.
    if isinstance(data, list):
        data = data[0] if data else {}
    token = data.get("token") or data.get("Token")
    if not token:
        raise PermanentError("ServiceToken response did not contain a token",
                             response_body=resp.text)
    return {"token": token, "refresh_token": data.get("refreshToken") or data.get("RefreshToken")}
