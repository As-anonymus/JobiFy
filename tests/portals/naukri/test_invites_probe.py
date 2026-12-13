from jobapp.portals.naukri.invites_probe import wanted


def test_wanted_filters_urls():
    assert wanted("https://www.naukri.com/mnjuser/inbox")
    assert wanted("https://www.naukri.com/cloudgateway-mailbox/v1/INVITES?x=1")
    assert wanted("https://www.naukri.com/api/NVites/list")
    assert wanted("https://www.naukri.com/x?tab=recommended")
    assert wanted("https://resman.naukri.com/api/recruiter/y")
    assert wanted("https://www.naukri.com/a/b?type=Recruiter")
    assert not wanted("https://www.naukri.com/jobapi/v3/search?x=1")
    assert not wanted("https://www.google.com/inbox")
    assert not wanted("https://naukri.com.evil.example/inbox")
    assert not wanted("https://www.naukri.com/static/invite.js")
    assert not wanted("https://www.naukri.com/inbox/logo.png?v=1")
    assert not wanted("https://static.naukimg.com/invite/font.woff2")


def test_wanted_takes_other_keywords():
    from jobapp.portals.naukri.invites_probe import wanted
    assert wanted("https://www.naukri.com/myapply/historypage", ("myapply",))
    assert not wanted("https://www.naukri.com/myapply/historypage")
