"""Error taxonomy that drives the retry policy.

The retry layer only cares about one distinction: *transient* (worth retrying) vs
*permanent* (do not retry). HTTP-status / response-body classification into one of
these lives in `response_parser.py`, so the rule can be refined later without touching
the transport or retry code.
"""


class KariyaHesabError(Exception):
    """Base for all KariyaHesab client errors."""

    def __init__(self, message, *, http_status=None, response_body=None):
        super().__init__(message)
        self.message = message
        self.http_status = http_status
        self.response_body = response_body


class TransientError(KariyaHesabError):
    """Retryable: network timeout, connection reset, 5xx, etc."""


class PermanentError(KariyaHesabError):
    """Not retryable: validation / business / 4xx errors."""
