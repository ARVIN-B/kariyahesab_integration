import frappe
from frappe.model.document import Document
from frappe.utils import add_to_date, get_datetime, now_datetime

from kariyahesab_integration.client import token as token_service
from kariyahesab_integration.client.http_client import ClientConfig, KisanClient


class KariyaHesabSettings(Document):
    def validate(self):
        if self.batch_size and self.batch_size < 1:
            frappe.throw("Batch Size must be at least 1")
        if self.max_workers and self.max_workers < 1:
            frappe.throw("Max Parallel Workers must be at least 1")
        if self.max_retries is not None and self.max_retries < 1:
            frappe.throw("Max Retries must be at least 1")

    # -- readiness ------------------------------------------------------------
    def ensure_ready(self):
        if not self.enabled:
            frappe.throw("KariyaHesab integration is disabled. Enable it in KariyaHesab Settings.")
        missing = [f for f in ("username", "password", "base_url") if not self.get(f)]
        if missing:
            frappe.throw("KariyaHesab Settings is incomplete. Missing: " + ", ".join(missing))

    # -- token management -----------------------------------------------------
    def get_token(self, force_refresh: bool = False) -> str:
        """Return a valid bearer token, using the cached one until it nears expiry.

        Logs in against /identity/api/ServiceToken when needed and caches the token on the
        singleton so concurrent batch workers reuse it instead of logging in per invoice.
        """
        if not force_refresh and self._cached_token_valid():
            return self.cached_token

        result = token_service.request_token(
            base_url=self.base_url,
            username=self.username,
            password=self.get_password("password"),
            economic_code=self.economic_code,
            timeout=int(self.request_timeout or 30),
        )
        expiry = add_to_date(
            now_datetime(),
            seconds=token_service.TOKEN_TTL_SECONDS - token_service.TOKEN_SAFETY_MARGIN_SECONDS,
        )
        # Persist atomically; reload so get_password sees the new value within this request.
        frappe.db.set_value("KariyaHesab Settings", None,
                            {"cached_token": result["token"], "token_expiry": expiry})
        frappe.db.commit()
        self.reload()
        return result["token"]

    def _cached_token_valid(self) -> bool:
        if not self.cached_token or not self.token_expiry:
            return False
        return get_datetime(self.token_expiry) > now_datetime()

    # -- client ---------------------------------------------------------------
    def build_client(self) -> KisanClient:
        config = ClientConfig(
            base_url=self.base_url or "https://mizeOnline.ir",
            timeout=int(self.request_timeout or 30),
            max_retries=int(self.max_retries or 3),
            backoff_base=float(self.retry_backoff_base or 2.0),
            max_backoff=float(self.max_backoff or 60.0),
        )
        return KisanClient(config, token_provider=self.get_token)


def get_settings() -> "KariyaHesabSettings":
    # Not cached: the token cache fields change during a run and must be read fresh.
    return frappe.get_doc("KariyaHesab Settings")
