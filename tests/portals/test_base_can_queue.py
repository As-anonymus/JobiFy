from types import SimpleNamespace as J

from jobapp.portals.base import can_queue

LI = "https://www.linkedin.com/jobs/view/4000000003"


def test_can_queue_linkedin_only_for_linkedin_hosts():
    assert can_queue(J(portal="linkedin", external_kind="other", external_url=LI))
    assert can_queue(J(portal="linkedin", external_kind="other", external_url="https://linkedin.com/jobs/view/1"))
    assert not can_queue(J(portal="linkedin", external_kind="other", external_url="https://boards.greenhouse.io/x/1"))
    assert not can_queue(J(portal="linkedin", external_kind="other", external_url="https://notlinkedin.com/jobs/1"))
    assert not can_queue(J(portal="linkedin", external_kind="other", external_url=None))
    assert can_queue(J(portal="linkedin", external_kind="workday", external_url="https://a.myworkdayjobs.com/x"))
    assert can_queue(J(portal="naukri", external_kind=None, external_url=None))
