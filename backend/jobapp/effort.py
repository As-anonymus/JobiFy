"""How much work a job still asks of the owner: the app applies, a form on the company's site, a site that
wants an account first, or something only a person can do (a post, a mail, a chat link)."""
from __future__ import annotations

from urllib.parse import urlsplit

from .portals.base import HANDOFF_KINDS, can_queue

# Application systems that ask for an account (or a code by mail) before the form.
ACCOUNT_HOSTS = ("oraclecloud.com", "taleo.net", "successfactors.com", "successfactors.eu", "sapsf.eu", "sapsf.com",
                 "icims.com", "avature.net", "accenture.com", "brassring.com", "darwinbox.in", "darwinbox.com",
                 "peoplestrong.com", "eightfold.ai", "amazon.jobs", "careers.google.com", "naukri.com", "indeed.com")
HAND_HOSTS = ("linkedin.com", "whatsapp.com", "wa.me", "t.me", "telegram.me", "lnkd.in", "facebook.com", "x.com")


def on_host(url: str | None, hosts: tuple[str, ...]) -> bool:
    host = (urlsplit(url or "").hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in hosts)


def of(app) -> str:
    """"app" | "form" | "account" | "hand"."""
    job = app.job
    if job.invite_kind in ("form", "mail"):
        return "hand"
    linkedin = job.portal == "linkedin" and on_host(job.external_url, ("linkedin.com",))
    if (job.external_kind in (None, *HANDOFF_KINDS) or linkedin) and can_queue(job) \
            and not (app.last_error or "").startswith("Not Easy Apply"):
        return "app"
    url = job.external_url
    if urlsplit(url or "").scheme not in ("http", "https") or on_host(url, HAND_HOSTS):
        return "hand"
    return "account" if on_host(url, ACCOUNT_HOSTS) else "form"
