import pytest

from jobapp.portals.closed import CLOSED_RE


@pytest.mark.parametrize("text", [
    "No longer accepting applications",
    "This job is no longer available",
    "This job has expired",
    "The position has been filled",
    "Job expired",
    "Applications are closed",
])
def test_closed_wording(text):
    assert CLOSED_RE.search(text)


@pytest.mark.parametrize("text", ["Apply now", "Easy Apply", "Accepting applications", "Similar jobs available"])
def test_open_wording(text):
    assert not CLOSED_RE.search(text)
