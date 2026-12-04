CHIP_ORDER = (
    "queued", "applying", "applied", "mail_sent", "viewed", "replied", "replied_probable",
    "interview", "rejected", "offer", "failed",
)
_OUTCOME_STATUSES = ("queued", "applying", "interview", "rejected", "offer", "failed")


def chips_for(status: str, event_kinds: list[str]) -> list[str]:
    present = set(event_kinds)
    if status == "applied":
        present.add("applied")
    if status in _OUTCOME_STATUSES:
        present.add(status)
    return [chip for chip in CHIP_ORDER if chip in present]
