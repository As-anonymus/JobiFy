import re
from dataclasses import dataclass
from urllib.parse import urlparse

_HOST = re.compile(r"^([a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com$", re.I)
_LOCALE = re.compile(r"^[a-z]{2}([-_][A-Za-z]{2})?$")


@dataclass(frozen=True)
class WorkdaySite:
    host: str
    tenant: str
    site: str

    @property
    def base_url(self) -> str:
        return f"https://{self.host}"

    @property
    def jobs_api(self) -> str:
        return f"https://{self.host}/wday/cxs/{self.tenant}/{self.site}/jobs"


def parse_careers_url(url: str) -> WorkdaySite:
    """https://<tenant>.wd<N>.myworkdayjobs.com/[<locale>/]<site>[/...] -> WorkdaySite."""
    parts = urlparse((url or "").strip())
    match = _HOST.match(parts.hostname or "")
    if parts.scheme != "https" or not match:
        raise ValueError("Not a Workday careers URL")
    segments = [s for s in parts.path.split("/") if s]
    if segments and _LOCALE.match(segments[0]):
        segments = segments[1:]
    if not segments:
        raise ValueError("Not a Workday careers URL")
    return WorkdaySite(host=parts.hostname.lower(), tenant=match.group(1).lower(), site=segments[0])


def normalise_workday_url(url: str | None) -> str | None:
    """scheme+host lowercased, query/fragment/leading locale/trailing slash dropped; None if not a URL."""
    parts = urlparse((url or "").strip())
    if not parts.hostname:
        return None
    segments = [s for s in parts.path.split("/") if s]
    if segments and _LOCALE.match(segments[0]):
        segments = segments[1:]
    return f"{parts.scheme.lower()}://{parts.hostname.lower()}/{'/'.join(segments)}".rstrip("/")


def workday_requisition(url: str | None) -> tuple[str, str] | None:
    """(tenant, requisition id), both lowercased, of a job URL ending .../Title_<reqid>."""
    parts = urlparse((url or "").strip())
    match = _HOST.match(parts.hostname or "")
    last = parts.path.rstrip("/").rsplit("/", 1)[-1]
    if not match or "_" not in last:
        return None
    return match.group(1).lower(), last.rsplit("_", 1)[1].lower()
