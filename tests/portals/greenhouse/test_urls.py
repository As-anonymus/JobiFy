import pytest

from jobapp.models import Job
from jobapp.portals.base import HANDOFF_KINDS, apply_portal, can_queue, external_kind, portal_label
from jobapp.portals.greenhouse.urls import GreenhouseJob, api_base, embed_url, parse_board, parse_job_url

US, EU = "boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"


@pytest.mark.parametrize("url", [
    "https://job-boards.greenhouse.io/capco/jobs/8419107",
    "https://boards.greenhouse.io/capco/jobs/8419107?gh_src=x",
    "https://job-boards.greenhouse.io/embed/job_app?for=capco&token=8419107",
    "https://boards.greenhouse.io/embed/job_app?for=Capco&token=8419107",
    "http://JOB-BOARDS.greenhouse.io/capco/jobs/8419107/",
])
def test_every_job_url_form_parses_the_same(url):
    assert parse_job_url(url) == GreenhouseJob("capco", "8419107", US)


def test_eu_boards_use_the_eu_api():
    assert parse_job_url("https://boards.eu.greenhouse.io/nice/jobs/5072026101?gh_jid=5072026101") == \
        GreenhouseJob("nice", "5072026101", EU)
    assert parse_job_url("https://job-boards.eu.greenhouse.io/nice/jobs/5072026101").api_host == EU


@pytest.mark.parametrize("url", [
    "https://acme.com/careers?gh_jid=1", "https://job-boards.greenhouse.io/capco", None, "",
    "https://evil-greenhouse.io/capco/jobs/1", "https://job-boards.greenhouse.io/capco/jobs/abc",
])
def test_non_job_urls_are_none(url):
    assert parse_job_url(url) is None


def test_parse_board_from_token_or_any_url():
    assert parse_board("  Capco ") == ("capco", US)
    assert parse_board("https://job-boards.greenhouse.io/capco") == ("capco", US)
    assert parse_board("https://job-boards.greenhouse.io/capco/jobs/8419107") == ("capco", US)
    assert parse_board("https://boards.eu.greenhouse.io/nice") == ("nice", EU)
    assert parse_board("not a board!") is None and parse_board("https://acme.com/x") is None


def test_embed_and_api_urls():
    job = GreenhouseJob("capco", "8419107", US)
    assert embed_url(job) == "https://job-boards.greenhouse.io/embed/job_app?for=capco&token=8419107"
    assert embed_url(GreenhouseJob("nice", "5", EU)) == "https://job-boards.eu.greenhouse.io/embed/job_app?for=nice&token=5"
    assert api_base("capco", US) == "https://boards-api.greenhouse.io/v1/boards/capco"
    # Greenhouse has one public API host; EU boards differ only in their form host (seen live 2026-12-13).
    assert api_base("nice", EU) == "https://boards-api.greenhouse.io/v1/boards/nice"


def test_external_kind_names_greenhouse():
    assert external_kind("https://job-boards.greenhouse.io/capco/jobs/1") == "greenhouse"
    assert external_kind("https://acme.wd3.myworkdayjobs.com/x/job/1") == "workday"
    assert external_kind("https://jobs.acme.com/1") == "other"
    assert HANDOFF_KINDS == ("workday", "greenhouse")


def test_a_naukri_job_linking_to_greenhouse_is_applied_by_greenhouse():
    job = Job(portal="naukri", portal_job_id="1", title="DS", company="Capco", url="https://naukri.com/1",
              external_url="https://job-boards.greenhouse.io/capco/jobs/1", external_kind="greenhouse")
    assert apply_portal(job) == "greenhouse" and can_queue(job)
    assert portal_label(job) == "Naukri → Greenhouse"
    own = Job(portal="greenhouse", portal_job_id="capco:1", title="DS", company="Capco", url="u")
    assert apply_portal(own) == "greenhouse" and can_queue(own)


def test_a_failed_greenhouse_job_can_be_taken_over_on_greenhouse_only():
    from types import SimpleNamespace

    from jobapp.takeover import host_allowed, takeover_eligible

    job = Job(portal="naukri", portal_job_id="1", title="DS", company="Capco", url="https://naukri.com/1",
              external_url="https://job-boards.greenhouse.io/capco/jobs/1", external_kind="greenhouse")
    assert takeover_eligible(SimpleNamespace(job=job, status="failed", last_error="CAPTCHA on Capco — apply manually"))
    assert not takeover_eligible(SimpleNamespace(job=job, status="failed", last_error="Submitted but no confirmation seen"))
    assert host_allowed("greenhouse", "https://job-boards.greenhouse.io/embed/job_app?for=capco&token=1")
    assert not host_allowed("greenhouse", "https://evil.example.com/")


def test_a_greenhouse_job_that_may_be_submitted_is_never_requeued():
    from jobapp.api.applications import queue_block
    from jobapp.models import Application

    job = Job(portal="naukri", portal_job_id="1", title="DS", company="Capco", url="https://naukri.com/1",
              external_url="https://job-boards.greenhouse.io/capco/jobs/1", external_kind="greenhouse")
    assert queue_block(Application(job=job, status="failed", last_error="Submitted but no confirmation seen"))
    assert queue_block(Application(job=job, status="failed", last_error="CAPTCHA on Capco — apply manually")) is None
