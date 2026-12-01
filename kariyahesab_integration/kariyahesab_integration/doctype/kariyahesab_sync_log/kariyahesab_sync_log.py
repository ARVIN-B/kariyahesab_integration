import json

import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime


class KariyaHesabSyncLog(Document):
    pass


def _redact(payload: dict) -> dict:
    """Never persist the token. (It is sent as a header, not in the body, but be safe.)"""
    if not isinstance(payload, dict):
        return payload
    safe = dict(payload)
    for key in ("api_token", "token", "Authorization"):
        if key in safe:
            safe[key] = "***redacted***"
    return safe


def create_log(
    *,
    reference_name: str,
    reference_doctype: str = "Sales Invoice",
    operation: str,
    endpoint: str,
    request_payload: dict,
    response_payload=None,
    response_summary: str = None,
    http_status: int = None,
    error_message: str = None,
    retry_count: int = 0,
    started_at=None,
    finished_at=None,
    triggered_by: str = None,
    final_status: str,
    kariya_factornum: str = None,
):
    """Write one audit row. Best-effort: logging must never break the sync flow."""
    finished_at = finished_at or now_datetime()
    duration_ms = None
    if started_at and finished_at:
        duration_ms = int((finished_at - started_at).total_seconds() * 1000)

    doc = frappe.get_doc(
        {
            "doctype": "KariyaHesab Sync Log",
            "reference_doctype": reference_doctype,
            "reference_name": reference_name,
            "operation": operation,
            "endpoint": endpoint,
            "request_payload": json.dumps(_redact(request_payload), ensure_ascii=False, indent=2),
            "response_payload": (
                response_payload
                if isinstance(response_payload, str)
                else json.dumps(response_payload, ensure_ascii=False, indent=2)
            )
            if response_payload is not None
            else None,
            "response_summary": response_summary,
            "http_status": http_status,
            "error_message": error_message,
            "retry_count": retry_count,
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_ms": duration_ms,
            "triggered_by": triggered_by or _current_trigger(),
            "final_status": final_status,
            "kariya_factornum": kariya_factornum,
        }
    )
    doc.flags.ignore_permissions = True
    doc.insert(ignore_permissions=True)
    return doc


def _current_trigger() -> str:
    user = getattr(frappe.session, "user", None)
    if not user or user == "Administrator" and frappe.flags.in_scheduler:
        return "Scheduler"
    if frappe.flags.in_scheduler:
        return "Scheduler"
    return f"User:{user}"
