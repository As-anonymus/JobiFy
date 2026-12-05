URL = "https://db.wd3.myworkdayjobs.com/en-US/DBWebSite"


def test_company_crud_and_duplicate_409(owner_client):
    assert owner_client.get("/api/workday/companies").json() == []
    r = owner_client.post("/api/workday/companies", json={"name": "Deutsche Bank", "careers_url": URL})
    assert r.status_code == 201
    c = r.json()
    assert (c["host"], c["tenant"], c["site"]) == ("db.wd3.myworkdayjobs.com", "db", "DBWebSite")
    assert c["enabled"] is True and c["source"] == "owner" and c["fail_streak"] == 0
    assert "password" not in c
    assert owner_client.post("/api/workday/companies", json={"name": "Dup", "careers_url": URL}).status_code == 409
    r = owner_client.patch(f"/api/workday/companies/{c['id']}", json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert [x["id"] for x in owner_client.get("/api/workday/companies").json()] == [c["id"]]
    assert owner_client.delete(f"/api/workday/companies/{c['id']}").status_code == 204
    assert owner_client.get("/api/workday/companies").json() == []


def test_bad_url_422(owner_client):
    r = owner_client.post("/api/workday/companies", json={"name": "X", "careers_url": "https://example.com/jobs"})
    assert r.status_code == 422


def test_unknown_id_404(owner_client):
    assert owner_client.patch("/api/workday/companies/999", json={"enabled": True}).status_code == 404
    assert owner_client.delete("/api/workday/companies/999").status_code == 404


def test_requires_session(client):
    assert client.get("/api/workday/companies").status_code == 401


def test_same_site_different_urls_is_409_and_canonical(owner_client):
    r = owner_client.post("/api/workday/companies", json={"name": "DB", "careers_url": URL})
    assert r.status_code == 201
    assert r.json()["careers_url"] == "https://db.wd3.myworkdayjobs.com/DBWebSite"
    for other in ("https://db.wd3.myworkdayjobs.com/DBWebSite/job/Pune/X_R1", "https://db.wd3.myworkdayjobs.com/DBWebSite"):
        assert owner_client.post("/api/workday/companies", json={"name": "DB2", "careers_url": other}).status_code == 409
    assert len(owner_client.get("/api/workday/companies").json()) == 1


def test_site_case_difference_is_409(owner_client):
    assert owner_client.post("/api/workday/companies", json={
        "name": "DB", "careers_url": "https://db.wd3.myworkdayjobs.com/DBWebSite"}).status_code == 201
    r = owner_client.post("/api/workday/companies", json={
        "name": "DB2", "careers_url": "https://db.wd3.myworkdayjobs.com/en-US/dbwebsite"})
    assert r.status_code == 409
