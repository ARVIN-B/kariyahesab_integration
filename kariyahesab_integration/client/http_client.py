"""Transport layer for the Kisan / mizeOnline API.

Responsibilities (and ONLY these):
  * obtain/refresh the bearer token (delegated to a token-provider callable)
  * perform POSTs with the token, a timeout, and JSON bodies
  * retry transient failures with exponential backoff + jitter
  * hand each raw reply to `response_parser` and surface a normalized ParsedResponse

It knows nothing about Sales Invoices — that is the sync layer's job. Response *meaning*
is delegated to `response_parser` (the swappable layer).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

import requests

from . import response_parser
from .exceptions import KariyaHesabError, PermanentError, TransientError

# Deterministic, RNG-free jitter ladder (keeps retries spread and tests reproducible).
_JITTER_LADDER = (0.0, 0.25, 0.5, 0.75)


@dataclass
class ClientConfig:
    base_url: str
    timeout: int = 30
    max_retries: int = 3
    backoff_base: float = 2.0
    max_backoff: float = 60.0


class KisanClient:
    # Endpoint paths (host comes from config.base_url). See KISAN_API.md.
    EP_SUBMIT = "/taxpayer/api/InvoiceExternalService_v6"
    EP_REVOKE = "/taxpayer/api/InvoiceExternalService_v6/InvoiceRevok"
    EP_DELETE = "/taxpayer/api/InvoiceExternalService_v6/DeleteByUniqueId/"
    EP_INQUIRY_UNIQUE = "/taxpayer/api/InvoiceExternalService_v6/InquiryByUniqueId"
    EP_INQUIRY_TAXSERIAL = "/taxpayer/api/InvoiceExternalService_v6/InquiryByTaxSerialNumber"
    EP_COMMODITY = "/taxpayer/api/CommodityServiceExternalService"
    EP_COMMODITY_INQUIRY = "/taxpayer/api/CommodityServiceExternalService/inquiryByCommodityCode"
    EP_PAYMENT = "/taxpayer/api/InvoicePaymentTerminal"
    EP_PAYMENT_INQUIRY_TAXSERIAL = "/taxpayer/api/InvoicePaymentTerminal/InquiryByTaxSerialNumber"
    EP_BUYER_INQUIRY = "/identity/api/Service/InquiryBuyerCollaboration"

    def __init__(self, config: ClientConfig, token_provider: Callable[[bool], str],
                 sleep: Callable[[float], None] = time.sleep):
        """token_provider(force_refresh: bool) -> str returns a valid bearer token."""
        self.config = config
        self._token_provider = token_provider
        self._sleep = sleep  # injectable for tests

    # -- public API -----------------------------------------------------------
    def submit_invoice(self, invoice_payload: dict, *, is_update: bool = False, on_attempt=None):
        """Submit (or edit) a single invoice. Body is an array of one, per the spec.

        `isUpdate` is a field of the invoice header object itself — editing an
        already-registered invoice is the same endpoint with isUpdate=true.
        """
        payload = dict(invoice_payload, isUpdate=bool(is_update))
        return self._post(self.EP_SUBMIT, [payload], on_attempt=on_attempt)

    def revoke_invoice(self, revoke_payload: dict, *, on_attempt=None):
        return self._post(self.EP_REVOKE, [revoke_payload], on_attempt=on_attempt)

    def delete_by_unique_id(self, unique_ids: list) -> dict:
        """Delete invoices not yet queued for the tax org. Returns the raw envelope."""
        return self.raw_post(self.EP_DELETE, list(unique_ids))

    def register_commodities(self, rows: list) -> dict:
        """Register goods/services so invoices referencing them are accepted.

        Returns the raw envelope: data[] rows carry per-item status (3 = registered).
        """
        return self.raw_post(self.EP_COMMODITY, list(rows))

    def inquiry_commodities(self, commodity_codes: list) -> dict:
        return self.raw_post(self.EP_COMMODITY_INQUIRY, list(commodity_codes))

    def register_payments(self, rows: list) -> dict:
        """Register payments for invoices settled as credit / cash+credit."""
        return self.raw_post(self.EP_PAYMENT, list(rows))

    def inquiry_payments_by_tax_serial(self, tax_serials: list) -> dict:
        return self.raw_post(self.EP_PAYMENT_INQUIRY_TAXSERIAL, list(tax_serials))

    def inquiry_buyer(self, buyer: dict) -> dict:
        """Validate buyer identity (type / nationalcode / postalcode / economiccode)."""
        return self.raw_post(self.EP_BUYER_INQUIRY, buyer)

    def inquiry_by_unique_id(self, unique_id: str) -> dict:
        """Status inquiry. Returns the raw envelope dict (status codes are List 7, NOT the
        submit 1/2/3 semantics — so this must bypass the submit-success parser)."""
        return self.raw_post(self.EP_INQUIRY_UNIQUE, [unique_id])

    def inquiry_by_tax_serial(self, tax_serial: str) -> dict:
        return self.raw_post(self.EP_INQUIRY_TAXSERIAL, [tax_serial])

    def raw_post(self, path: str, json_body) -> dict:
        """POST that retries only on transport/5xx and returns the parsed JSON envelope.

        Unlike `_post`, it does not apply submit-success interpretation — used for inquiries.
        """
        import json as _json

        url = self.config.base_url.rstrip("/") + path
        last_exc = None
        for attempt in range(1, self.config.max_retries + 1):
            token = self._token_provider(attempt > 1)
            headers = {"Authorization": f"Bearer {token}", "content-type": "application/json"}
            try:
                resp = requests.post(url, json=json_body, headers=headers,
                                     timeout=self.config.timeout)
            except (requests.Timeout, requests.ConnectionError) as e:
                last_exc = TransientError(f"Network error: {e}")
                self._maybe_backoff(attempt)
                continue
            if resp.status_code >= 500:
                last_exc = TransientError(f"Server error HTTP {resp.status_code}")
                self._maybe_backoff(attempt)
                continue
            if resp.status_code >= 400:
                raise PermanentError(f"Inquiry rejected (HTTP {resp.status_code}): {resp.text[:300]}",
                                     http_status=resp.status_code, response_body=resp.text)
            try:
                return _json.loads(resp.text or "{}")
            except ValueError as e:
                raise PermanentError(f"Inquiry returned non-JSON: {resp.text[:200]}") from e
        raise last_exc or TransientError("Inquiry failed after retries")

    # -- core with retry ------------------------------------------------------
    def _post(self, path: str, json_body, *, on_attempt=None):
        url = self.config.base_url.rstrip("/") + path
        last_exc: Optional[KariyaHesabError] = None
        attempts = 0

        for attempt in range(1, self.config.max_retries + 1):
            attempts = attempt
            # Force a token refresh on the first retry after an auth-ish failure is cheap and safe.
            token = self._token_provider(attempt > 1)
            headers = {
                "Authorization": f"Bearer {token}",
                "content-type": "application/json",
            }

            http_status = None
            raw_body = ""
            try:
                resp = requests.post(url, json=json_body, headers=headers,
                                     timeout=self.config.timeout)
                http_status = resp.status_code
                raw_body = resp.text or ""
            except (requests.Timeout, requests.ConnectionError) as e:
                last_exc = TransientError(f"Network error: {e}")
                if on_attempt:
                    on_attempt(attempt, None, str(e), retrying=attempt < self.config.max_retries)
                self._maybe_backoff(attempt)
                continue
            except requests.RequestException as e:
                raise PermanentError(f"Request error: {e}") from e

            parsed = response_parser.parse(http_status, raw_body)
            if parsed.success:
                if on_attempt:
                    on_attempt(attempt, http_status, None, retrying=False)
                return _CallResult(parsed, attempt, json_body, url)

            try:
                response_parser.raise_for_result(parsed)
            except PermanentError:
                if on_attempt:
                    on_attempt(attempt, http_status, parsed.error_message, retrying=False)
                return _CallResult(parsed, attempt, json_body, url)
            except TransientError as e:
                last_exc = e
                if on_attempt:
                    on_attempt(attempt, http_status, parsed.error_message,
                               retrying=attempt < self.config.max_retries)
                self._maybe_backoff(attempt)
                continue

        raise last_exc or TransientError("Kisan request failed after retries")

    def _maybe_backoff(self, attempt: int):
        if attempt >= self.config.max_retries:
            return
        delay = min(self.config.backoff_base * (2 ** (attempt - 1)), self.config.max_backoff)
        delay += _JITTER_LADDER[attempt % len(_JITTER_LADDER)]
        self._sleep(delay)


@dataclass
class _CallResult:
    parsed: "response_parser.ParsedResponse"
    attempts: int
    request_payload: object
    endpoint: str
