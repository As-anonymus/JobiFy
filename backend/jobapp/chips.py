CHIP_ORDER = (
    "queued", "applying", "applied", "mail_sent", "followed_up", "viewed", "replied", "replied_probable",
    "not_shortlisted", "interview", "rejected", "offer", "failed", "takeover_queued", "takeover",
)
CHIP_LABELS = {"followed_up": "Followed up", "takeover": "Taking over", "takeover_queued": "Take over queued"}
_STATUS_CHIPS = ("queued", "applying", "interview", "rejected", "offer", "failed", "takeover_queued", "takeover")
# Apply-lifecycle states that pass: shown only while they are the current status, never from history
# (round 7: a retried application showed "Queued Failed" after it had moved on).
_TRANSIENT = frozenset({"queued", "applying", "failed", "needs_answer", "takeover_queued", "takeover"})


def chips_for(status: str, event_kinds: list[str]) -> list[str]:
    present = set(event_kinds) - _TRANSIENT
    if status == "applied":
        present.add("applied")
    if status in _STATUS_CHIPS:
        present.add(status)
    return [chip for chip in CHIP_ORDER if chip in present]
