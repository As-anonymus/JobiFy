def test_resume_info_and_404(owner_client, settings):
    assert owner_client.get("/api/resume").status_code == 404
    settings.resume_path.parent.mkdir(parents=True, exist_ok=True)
    settings.resume_path.write_bytes(b"%PDF-1.4 hello")
    r = owner_client.get("/api/resume")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == settings.resume_path.name and body["size_bytes"] == 14
    assert body["modified_at"]


def test_resume_owner_only(client):
    assert client.get("/api/resume").status_code in (401, 403)
