from __future__ import annotations

import re
from urllib.parse import urlencode

from jobapp.matching import ProfileSpec

# Provisional IDs: verified or corrected against the live filter clusters in the probe step.
WORK_MODE_PARAM = "wfhType"
WORK_MODE_IDS = {"office": "0", "remote": "2", "hybrid": "3"}
COMPANY_TYPE_PARAM = "qbusinessSize"
COMPANY_TYPE_IDS: dict[str, str] = {}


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
        if ctype in COMPANY_TYPE_IDS:
            params.append((COMPANY_TYPE_PARAM, COMPANY_TYPE_IDS[ctype]))
    return f"{path}?{urlencode(params)}"
