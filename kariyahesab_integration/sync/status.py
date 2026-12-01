"""Single source of truth for sync-status values and their UI indicator colors.

Used by custom-field options, the state machine, list-view indicators and reports.
"""


class SyncStatus:
    NOT_SENT = "Not Sent"
    QUEUED = "Queued"
    SENDING = "Sending"
    SENT = "Sent Successfully"
    FAILED = "Failed"
    RETRYING = "Retrying"
    VOIDED = "Voided"

    @classmethod
    def all(cls):
        return [
            cls.NOT_SENT,
            cls.QUEUED,
            cls.SENDING,
            cls.SENT,
            cls.FAILED,
            cls.RETRYING,
            cls.VOIDED,
        ]

    # Statuses that are eligible to be (re)sent by the scheduler / bulk actions.
    @classmethod
    def eligible(cls):
        return [cls.NOT_SENT, cls.FAILED, cls.RETRYING]

    # Frappe indicator color per status (used in list view / form).
    COLORS = {
        NOT_SENT: "gray",
        QUEUED: "blue",
        SENDING: "orange",
        SENT: "green",
        FAILED: "red",
        RETRYING: "yellow",
        VOIDED: "gray",
    }


class FinalStatus:
    """Outcome recorded on a single Sync Log row."""

    SUCCESS = "Success"
    FAILED = "Failed"
    RETRYING = "Retrying"


class ModianStatus:
    """Invoice status in the Kisan terminal / Modian (List 7 in KISAN_API.md)."""

    TITLES = {
        1: "Initial registration",
        3: "Confirmed by seller",
        4: "Confirmation cancelled by seller",
        8: "Sending to tax",
        9: "In tax-inquiry queue",
        10: "Under review by trusted company",
        12: "Queued for re-send to tax",
        14: "Posted in Karpoosheh",
        15: "Correction — reference invoice",
        16: "Sales-return — reference invoice",
        17: "Void — reference invoice",
        18: "Needs taxpayer review",
        19: "Archived",
    }

    # Statuses we no longer need to poll: settled in Karpoosheh, archived, void-ref,
    # or flagged for manual review.
    FINAL = {14, 17, 18, 19}

    IN_KARPOOSHEH = 14
    # Pre-queue states where DeleteByUniqueId is still allowed (the invoice has
    # not yet been queued/sent to the tax organization).
    DELETABLE = {1, 2, 3, 4}

    @classmethod
    def title(cls, code):
        try:
            return cls.TITLES.get(int(code), f"Status {code}")
        except (ValueError, TypeError):
            return None
