"""★ THE SWAPPABLE LAYER ★ — now calibrated to the real Kisan / mizeOnline contract.

This is the ONLY module that interprets the API reply. Everything else (retry, status
transitions, logging, reports, UI) consumes the normalized ``ParsedResponse`` and never
looks at the raw HTTP body.

Kisan envelope (see ../../KISAN_API.md §4):

    {
      "error": false,
      "message": null,
      "data": [
        { "status": 3, "uniqueId": "...", "trakingId": "...",
          "taxSerialNumber": "A0000...", "description": "", "title": "" }
      ]
    }

Per-row `status` (List 2 for submit): 1 = invalid (e.g. unregistered commodity),
2 = duplicate invoice, 3 = registered successfully. A 22-char `taxSerialNumber` is
assigned when status == 3.

We treat one request = one invoice (body is an array of 1), so we read data[0].
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional

from .exceptions import PermanentError, TransientError

STATUS_INVALID = 1
STATUS_DUPLICATE = 2
STATUS_SUCCESS = 3


@dataclass
class ParsedResponse:
    success: bool
    http_status: Optional[int]
    raw_body: str
    invoice_number: Optional[str] = None       # 22-char taxSerialNumber, when assigned
    status_code: Optional[int] = None           # per-row status (List 2)
    tracking_id: Optional[str] = None
    unique_id: Optional[str] = None
    error_message: Optional[str] = None
    error_field: Optional[str] = None           # `title` — which field errored
    transient: bool = False
    data: dict = field(default_factory=dict)

    def summary(self) -> str:
        if self.success:
            s = f"OK status={self.status_code}"
            if self.invoice_number:
                s += f" tax#{self.invoice_number}"
            return s
        kind = "transient" if self.transient else "permanent"
        detail = self.error_message or self.raw_body[:160]
        fld = f" [{self.error_field}]" if self.error_field else ""
        return f"FAIL/{kind} (HTTP {self.http_status}, status={self.status_code}){fld}: {detail}"


def parse(http_status: Optional[int], raw_body: str) -> ParsedResponse:
    """Normalize a raw HTTP reply into a ParsedResponse."""
    # --- transport-level failures first -------------------------------------
    if http_status is None or http_status >= 500:
        return ParsedResponse(success=False, http_status=http_status, raw_body=raw_body,
                              error_message="Server/network error", transient=True)

    body = _safe_json(raw_body)
    if http_status >= 400:
        # 4xx: not retryable. Try to surface the envelope message if present.
        msg = body.get("message") if isinstance(body, dict) else None
        return ParsedResponse(success=False, http_status=http_status, raw_body=raw_body,
                              error_message=msg or f"HTTP {http_status}", transient=False)

    # --- 2xx: inspect the Kisan envelope ------------------------------------
    if not isinstance(body, dict):
        return ParsedResponse(success=False, http_status=http_status, raw_body=raw_body,
                              error_message="Unexpected non-JSON 2xx body", transient=False)

    if body.get("error"):
        # Envelope-level error -> permanent (business/validation).
        return ParsedResponse(success=False, http_status=http_status, raw_body=raw_body,
                              error_message=body.get("message") or "error=true",
                              transient=False, data=body)

    row = _first_row(body.get("data"))
    status = row.get("status") if row else None
    tax_serial = row.get("taxSerialNumber") if row else None
    success = status == STATUS_SUCCESS

    return ParsedResponse(
        success=success,
        http_status=http_status,
        raw_body=raw_body,
        invoice_number=tax_serial if success else None,
        status_code=status,
        tracking_id=(row.get("trakingId") or row.get("trackingId")) if row else None,
        unique_id=row.get("uniqueId") if row else None,
        error_message=None if success else (row.get("description") if row else "Unknown error"),
        error_field=None if success else (row.get("title") if row else None),
        transient=False,
        data=body,
    )


def raise_for_result(parsed: ParsedResponse) -> ParsedResponse:
    """Translate a failed ParsedResponse into the exception the retry layer expects."""
    if parsed.success:
        return parsed
    err_cls = TransientError if parsed.transient else PermanentError
    raise err_cls(parsed.error_message or "Kisan request failed",
                  http_status=parsed.http_status, response_body=parsed.raw_body)


def _first_row(data):
    if isinstance(data, list):
        return data[0] if data else {}
    if isinstance(data, dict):
        return data
    return {}


def _safe_json(raw_body: str):
    if not raw_body:
        return None
    try:
        return json.loads(raw_body)
    except (ValueError, TypeError):
        return None
