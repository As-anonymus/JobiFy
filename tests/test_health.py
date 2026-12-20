def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    import tomllib
    version = tomllib.loads(open("pyproject.toml").read())["project"]["version"]
    assert r.json() == {"ok": True, "version": version, "machine": "Mac"}


def test_local_day_bounds_uses_kolkata():
    from datetime import datetime, timezone
    from jobapp.timeutil import local_day_bounds
    start, end = local_day_bounds(datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc))  # 01:30 IST on Dec 5
    assert start == datetime(2026, 12, 4, 18, 30, tzinfo=timezone.utc)
    assert end == datetime(2026, 12, 5, 18, 30, tzinfo=timezone.utc)


def test_the_machine_is_named_for_its_system():
    from jobapp.host import machine_name
    assert (machine_name("darwin"), machine_name("win32"), machine_name("linux")) == ("Mac", "PC", "computer")
