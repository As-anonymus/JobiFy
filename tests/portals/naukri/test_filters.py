from urllib.parse import parse_qs, urlparse

from jobapp.portals.naukri.filters import WORK_MODE_IDS, WORK_MODE_PARAM, build_search_url
from helpers import spec


def test_build_search_url_basic():
    u = build_search_url(spec(keywords=("Data Scientist", "ML"), locations=("Pune", "Remote"), work_modes=("hybrid",), exp_min=2, posted_within_days=3))
    assert u.startswith("https://www.naukri.com/data-scientist-jobs-in-pune?")
    q = parse_qs(urlparse(u).query)
    assert q["k"] == ["Data Scientist, ML"] and q["l"] == ["Pune"] and q["jobAge"] == ["3"] and q["experience"] == ["2"]
    assert q[WORK_MODE_PARAM] == [WORK_MODE_IDS["hybrid"]]


def test_page_suffix():
    assert "-jobs-in-pune-2?" in build_search_url(spec(locations=("Pune",)), page=2)


def test_defaults_to_india_and_omits_empty_params():
    u = build_search_url(spec(locations=("Remote",), exp_min=None, work_modes=()))
    assert u.startswith("https://www.naukri.com/data-scientist-jobs-in-india?")
    q = parse_qs(urlparse(u).query)
    assert "l" not in q and "experience" not in q and WORK_MODE_PARAM not in q


def test_live_verified_params_and_ids():
    from jobapp.portals.naukri.filters import COMPANY_TYPE_IDS, COMPANY_TYPE_PARAM

    assert COMPANY_TYPE_PARAM == "qbusinessSize" and WORK_MODE_PARAM == "wfhType"
    assert WORK_MODE_IDS == {"office": "0", "remote": "2", "hybrid": "3"}
    assert COMPANY_TYPE_IDS["startup"] == "62"
    assert "qbusinessSize=62" in build_search_url(spec(company_types=("startup",), work_modes=()))
    assert "wfhType=2" in build_search_url(spec(work_modes=("remote",)))
    q = parse_qs(urlparse(build_search_url(spec(company_types=("Startup", "Foreign MNC", "unknown"), work_modes=()))).query)
    assert q["qbusinessSize"] == ["62", "213"]


def test_no_job_type_param_sent():
    q = parse_qs(urlparse(build_search_url(spec(job_types=("contract",), company_types=(), work_modes=()))).query)
    assert set(q) == {"k", "l", "jobAge"}
