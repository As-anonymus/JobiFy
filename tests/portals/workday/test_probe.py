from jobapp.portals.workday.probe import wanted


def test_probe_wanted_filters_urls():
    assert wanted("https://db.wd3.myworkdayjobs.com/wday/cxs/db/DBWebSite/jobs")
    assert wanted("https://db.wd3.myworkdayjobs.com/wday/cxs/db/DBWebSite/job/Pune/Data-Scientist_R1")
    assert not wanted("https://db.wd3.myworkdayjobs.com/en-US/DBWebSite")
    assert not wanted("https://db.wd3.myworkdayjobs.com/assets/app.js")
