from fastapi.testclient import TestClient

from jobapp.main import create_app


def _client(tmp_path, settings_factory):
    (tmp_path / "index.html").write_text("<html>app</html>")
    (tmp_path / "manifest.webmanifest").write_text('{"name":"Job App"}')
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "a.js").write_text("console.log(1)")
    return TestClient(create_app(settings_factory(frontend_dist=tmp_path)))


def test_spa_fallback(tmp_path, settings_factory):
    c = _client(tmp_path, settings_factory)
    assert c.get("/tracker").text == "<html>app</html>"
    assert c.get("/").text == "<html>app</html>"
    assert c.get("/api/nope").status_code == 404
    assert c.get("/api/nope").headers["content-type"].startswith("application/json")
    assert c.get("/auth/nope").status_code == 404


def test_serves_assets_and_top_level_files(tmp_path, settings_factory):
    c = _client(tmp_path, settings_factory)
    assert c.get("/assets/a.js").text == "console.log(1)"
    assert c.get("/manifest.webmanifest").json() == {"name": "Job App"}
    assert c.get("/assets/missing.js").status_code == 404


def test_no_dist_means_no_spa(tmp_path, settings_factory):
    c = TestClient(create_app(settings_factory(frontend_dist=tmp_path / "none")))
    assert c.get("/tracker").status_code == 404


def test_serves_the_source_icons_folder(tmp_path, settings_factory):
    (tmp_path / "logos").mkdir()
    (tmp_path / "logos" / "naukri.png").write_bytes(b"\x89PNG icon")
    c = _client(tmp_path, settings_factory)
    r = c.get("/logos/naukri.png")
    assert r.content == b"\x89PNG icon" and r.headers["content-type"] == "image/png"
    assert c.get("/logos/missing.png").status_code == 404
    assert c.get("/logos/../index.html").text == "<html>app</html>"  # no climbing out of the folder
