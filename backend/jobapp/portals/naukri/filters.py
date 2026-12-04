from __future__ import annotations

import re
from urllib.parse import urlencode

from jobapp.matching import ProfileSpec

# wfhType ids verified against the live "clusters" (0 office, 3 hybrid, 2 remote).
WORK_MODE_PARAM = "wfhType"
WORK_MODE_IDS = {"office": "0", "remote": "2", "hybrid": "3"}
# The cluster key is "business_size" but the URL param is "qbusinessSize" (live check 2026-12-04:
# qbusinessSize=62 returned the Startup count; business_size=62 was ignored). wfhType=2 also verified.
# Postings carry no company type, so this only narrows the search server-side.
COMPANY_TYPE_PARAM = "qbusinessSize"
COMPANY_TYPE_IDS: dict[str, str] = {
    "foreign mnc": "213",
    "corporate": "211",
    "indian mnc": "217",
    "startup": "62",
    "others": "63",
}
# Naukri has no contract/full-time filter, so no job-type param is ever sent.


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def build_search_url(profile: ProfileSpec, page: int = 1) -> str:
    locations = [loc for loc in profile.locations if loc.strip().lower() != "remote"]
    keyword = profile.keywords[0] if profile.keywords else ""
    city = slug(locations[0]) if locations else "india"
    path = f"https://www.naukri.com/{slug(keyword)}-jobs-in-{city}"
    if page > 1:
        path += f"-{page}"
    params: list[tuple[str, str]] = [("k", ", ".join(profile.keywords))]
    if locations:
        params.append(("l", ", ".join(locations)))
    params.append(("jobAge", str(profile.posted_within_days)))
    if profile.exp_min is not None:
        params.append(("experience", str(profile.exp_min)))
    for mode in profile.work_modes:
        if mode in WORK_MODE_IDS:
            params.append((WORK_MODE_PARAM, WORK_MODE_IDS[mode]))
    for ctype in profile.company_types:
        if ctype.strip().lower() in COMPANY_TYPE_IDS:
            params.append((COMPANY_TYPE_PARAM, COMPANY_TYPE_IDS[ctype.strip().lower()]))
    return f"{path}?{urlencode(params)}"
