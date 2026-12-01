"""Tests for the reconciliation classifier (pure, no Frappe)."""

import sys
import types

if "frappe" not in sys.modules:
    sys.modules["frappe"] = types.ModuleType("frappe")

from kariyahesab_integration.sync import reconcile
from kariyahesab_integration.sync.status import SyncStatus

STUCK = 24


def test_sent_and_posted_in_karpoosheh_is_healthy():
    assert reconcile.classify(SyncStatus.SENT, 14, 100, STUCK) is None


def test_failed_is_critical_regardless_of_time():
    reason, sev = reconcile.classify(SyncStatus.FAILED, None, 0, STUCK)
    assert sev == reconcile.SEV_CRITICAL


def test_needs_review_is_critical():
    reason, sev = reconcile.classify(SyncStatus.SENT, 18, 1, STUCK)
    assert sev == reconcile.SEV_CRITICAL and "review" in reason.lower()


def test_in_progress_within_window_is_ok():
    assert reconcile.classify(SyncStatus.SENT, 9, 5, STUCK) is None


def test_in_progress_overdue_is_flagged():
    reason, sev = reconcile.classify(SyncStatus.SENT, 9, 48, STUCK)
    assert sev == reconcile.SEV_WARNING and "stuck" in reason.lower()


def test_sent_no_status_overdue():
    reason, sev = reconcile.classify(SyncStatus.SENT, None, 48, STUCK)
    assert sev == reconcile.SEV_WARNING


def test_never_sent_overdue():
    reason, sev = reconcile.classify(SyncStatus.NOT_SENT, None, 48, STUCK)
    assert "never sent" in reason.lower()


def test_never_sent_within_window_ok():
    assert reconcile.classify(SyncStatus.NOT_SENT, None, 1, STUCK) is None


def test_retrying_overdue():
    reason, sev = reconcile.classify(SyncStatus.RETRYING, None, 48, STUCK)
    assert sev == reconcile.SEV_WARNING


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))
