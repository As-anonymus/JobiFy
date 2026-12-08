BODY = {"label": "Notice", "answer": "30 days", "aliases": ["notice"], "kind": "text", "sensitive": False}


def test_crud_round_trip(owner_client):
    r = owner_client.post("/api/answers", json={**BODY, "label": "Zodiac sign", "aliases": ["zodiac"]})
    assert r.status_code == 201
    out = r.json()
    assert out["usage_count"] == 0 and out["updated_at"]
    aid = out["id"]
    r = owner_client.put(f"/api/answers/{aid}", json={**BODY, "label": "Zodiac sign", "answer": "Leo"})
    assert r.status_code == 200 and r.json()["answer"] == "Leo"
    assert owner_client.delete(f"/api/answers/{aid}").status_code == 204
    assert all(a["id"] != aid for a in owner_client.get("/api/answers").json())


def test_search_label_and_aliases(owner_client):
    assert len(owner_client.get("/api/answers").json()) == 22  # seeds (R16 added Degree, Field of study, LinkedIn URL; round 3 "Previously worked…")
    labels = [a["label"] for a in owner_client.get("/api/answers", params={"q": "relocation"}).json()]
    assert labels == ["Willing to relocate"]
    labels = [a["label"] for a in owner_client.get("/api/answers", params={"q": "notice"}).json()]
    assert labels == ["Notice period"]


def test_unknown_id_404(owner_client):
    assert owner_client.put("/api/answers/9999", json=BODY).status_code == 404
    assert owner_client.delete("/api/answers/9999").status_code == 404


def test_requires_session(client):
    assert client.get("/api/answers").status_code == 401


def test_rejects_bad_kind(owner_client):
    assert owner_client.post("/api/answers", json={**BODY, "kind": "moon"}).status_code == 422


def test_date_kinds_accepted(owner_client):
    for kind in ("date", "month", "year"):
        r = owner_client.post("/api/answers", json={**BODY, "label": f"Start {kind}", "kind": kind})
        assert r.status_code in (200, 201) and r.json()["kind"] == kind
