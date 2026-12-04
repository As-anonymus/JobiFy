from jobapp.chips import chips_for


def test_chips():
    assert chips_for("applied", ["matched", "applied", "mail_sent"]) == ["applied", "mail_sent"]
    assert chips_for("interview", ["applied", "status_set"]) == ["applied", "interview"]


def test_chips_applied_status_without_event_and_failed():
    assert chips_for("applied", []) == ["applied"]
    assert chips_for("failed", []) == ["failed"]
    assert chips_for("matched", ["matched"]) == []
