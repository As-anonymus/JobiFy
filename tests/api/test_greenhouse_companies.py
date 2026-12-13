import pytest

from jobapp.api import greenhouse as gh_api


@pytest.fixture(autouse=True)
def boards(monkeypatch):
    known = {("capco", "boards-api.greenhouse.io"): {"name": "Capco"},
             ("nice", "boards-api.eu.greenhouse.io"): {"name": "NiCE"}}
    looked = []

    async def fetch_board(token, api_host):
        looked.append((token, api_host))
        return known.get((token, api_host))

    monkeypatch.setattr(gh_api, "fetch_board", fetch_board)
    return looked


def test_add_by_link_names_it_from_greenhouse(owner_client):
    assert owner_client.get("/api/greenhouse/companies").json() == []
    r = owner_client.post("/api/greenhouse/companies", json={"link": "https://job-boards.greenhouse.io/capco/jobs/8419107"})
    assert r.status_code == 201
    c = r.json()
    assert (c["name"], c["token"], c["api_host"], c["source"], c["enabled"]) == \
        ("Capco", "capco", "boards-api.greenhouse.io", "owner", True)


def test_same_board_any_form_is_409(owner_client):
    assert owner_client.post("/api/greenhouse/companies", json={"link": " Capco "}).status_code == 201
    for other in ("https://boards.greenhouse.io/capco", "https://job-boards.greenhouse.io/embed/job_app?for=capco&token=1"):
        assert owner_client.post("/api/greenhouse/companies", json={"link": other}).status_code == 409
    assert len(owner_client.get("/api/greenhouse/companies").json()) == 1


def test_eu_board(owner_client):
    r = owner_client.post("/api/greenhouse/companies", json={"link": "https://boards.eu.greenhouse.io/nice/jobs/5"})
    assert r.status_code == 201 and r.json()["api_host"] == "boards-api.eu.greenhouse.io"


def test_unknown_board_and_bad_link_are_422(owner_client, boards):
    r = owner_client.post("/api/greenhouse/companies", json={"link": "nosuchco"})
    assert r.status_code == 422 and r.json()["detail"] == "Not a Greenhouse board"
    boards.clear()
    r = owner_client.post("/api/greenhouse/companies", json={"link": "https://acme.com/careers"})
    assert r.status_code == 422 and boards == []  # never looked up


def test_toggle_delete_and_404(owner_client):
    c = owner_client.post("/api/greenhouse/companies", json={"link": "capco"}).json()
    r = owner_client.patch(f"/api/greenhouse/companies/{c['id']}", json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert owner_client.delete(f"/api/greenhouse/companies/{c['id']}").status_code == 204
    assert owner_client.patch("/api/greenhouse/companies/999", json={"enabled": True}).status_code == 404
    assert owner_client.delete("/api/greenhouse/companies/999").status_code == 404


def test_requires_session(client):
    assert client.get("/api/greenhouse/companies").status_code == 401
