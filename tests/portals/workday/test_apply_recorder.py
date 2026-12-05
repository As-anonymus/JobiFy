from jobapp.portals.workday.apply_recorder import wanted


def test_recorder_wanted_filters_urls():
    assert wanted("https://db.wd3.myworkdayjobs.com/wday/cxs/db/DBWebSite/job/x/apply")
    assert wanted("https://db.wd3.myworkdayjobs.com/wday/authgwy/db/login?x=1")
    assert not wanted("https://db.wd3.myworkdayjobs.com/en-US/DBWebSite/job/x")
    assert not wanted("https://db.wd3.myworkdayjobs.com/assets/app.js?next=/wday/")
