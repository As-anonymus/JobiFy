from jobapp.portals.naukri.apply_recorder import _slug, wanted


def test_recorder_filters_urls():
    assert wanted("https://www.naukri.com/cloudgateway-workflow/x/v1/apply")
    assert wanted("https://www.naukri.com/chatbot/v2/start")
    assert wanted("https://www.naukri.com/api/Workflow/step")
    assert wanted("https://www.naukri.com/q/questionnaire/1")
    assert not wanted("https://www.naukri.com/jobapi/v3/search?x=1")
    assert not wanted("https://static.naukimg.com/logo.png")


def test_slug_uses_sanitized_last_segment():
    assert _slug("https://a.com/x/v1/apply?id=1") == "apply"
    assert _slug("https://a.com/x/we ird$.json/") == "we_ird_json"
