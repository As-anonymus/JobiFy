from jobapp.chips import chips_for


def test_chips():
    assert chips_for("applied", ["matched", "applied", "mail_sent"]) == ["applied", "mail_sent"]
    assert chips_for("interview", ["applied", "status_set"]) == ["applied", "interview"]


def test_chips_applied_status_without_event_and_failed():
    assert chips_for("applied", []) == ["applied"]
    assert chips_for("failed", []) == ["failed"]
    assert chips_for("matched", ["matched"]) == []


def test_chips_apply_lifecycle_statuses():
    assert chips_for("queued", ["matched", "queued"]) == ["queued"]
    assert chips_for("applying", []) == ["applying"]
    assert chips_for("failed", ["queued"]) == ["failed"]  # round 7: queued is no longer current
    assert chips_for("needs_answer", ["matched"]) == []


def test_transient_states_only_when_current():
    """Round 7 (owner): a retried application must not keep "Queued Failed" from its history."""
    history = ["matched", "queued", "applying", "failed", "requeued", "queued", "applying", "needs_answer",
               "answered", "queued", "applying"]
    assert chips_for("queued", history) == ["queued"]
    assert chips_for("applying", history) == ["applying"]
    assert chips_for("needs_answer", history) == []
    assert chips_for("applied", [*history, "applied", "mail_sent", "viewed"]) == ["applied", "mail_sent", "viewed"]
    assert chips_for("interview", [*history, "applied", "replied", "interview"]) == ["applied", "replied", "interview"]
    assert chips_for("rejected", ["applied", "replied_probable", "rejected"]) == \
        ["applied", "replied_probable", "rejected"]


def test_takeover_chips_only_while_current():
    assert chips_for("takeover", ["takeover_queued"]) == ["takeover"]
    assert chips_for("takeover_queued", []) == ["takeover_queued"]
    assert chips_for("needs_answer", ["takeover_queued", "takeover_ended"]) == []
    from jobapp.chips import CHIP_LABELS

    assert CHIP_LABELS == {"followed_up": "Followed up", "takeover": "Taking over",
                           "takeover_queued": "Take over queued"}


def test_followed_up_chip_follows_mail_sent():
    assert chips_for("applied", ["followed_up", "mail_sent", "applied"]) == ["applied", "mail_sent", "followed_up"]


def test_not_shortlisted_shows_as_a_chip_from_history():
    from jobapp.chips import chips_for
    assert chips_for("applied", ["applied", "viewed", "not_shortlisted"]) == ["applied", "viewed", "not_shortlisted"]
