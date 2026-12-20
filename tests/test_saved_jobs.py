"""Review › Saved: company-site jobs the owner keeps to apply to later, by hand."""


def test_saving_puts_a_job_on_the_saved_list_until_it_is_applied(owner_client, make_application):
    app = make_application(status="matched", company="Kite")
    other = make_application(status="matched", company="Zeta")
    assert owner_client.get("/api/review").json()["saved"] == []

    r = owner_client.put(f"/api/applications/{app.id}/saved", json={"saved": True})
    assert r.status_code == 200 and r.json()["saved_at"]
    saved = owner_client.get("/api/review").json()["saved"]
    assert [c["id"] for c in saved] == [app.id]
    assert other.id in [c["id"] for c in owner_client.get("/api/review").json()["ready"]]  # still in New too

    first = r.json()["saved_at"]
    assert owner_client.put(f"/api/applications/{app.id}/saved", json={"saved": True}).json()["saved_at"] == first

    owner_client.post(f"/api/applications/{app.id}/mark-applied")
    assert owner_client.get("/api/review").json()["saved"] == []  # applied: off the list


def test_unsaving_takes_it_off(owner_client, make_application):
    app = make_application(status="skipped")
    owner_client.put(f"/api/applications/{app.id}/saved", json={"saved": True})
    assert [c["id"] for c in owner_client.get("/api/review").json()["saved"]] == [app.id]  # a skipped job can stay saved
    r = owner_client.put(f"/api/applications/{app.id}/saved", json={"saved": False})
    assert r.json()["saved_at"] is None and owner_client.get("/api/review").json()["saved"] == []
    assert owner_client.put("/api/applications/9999/saved", json={"saved": True}).status_code == 404


def test_a_saved_job_that_was_skipped_can_still_be_marked_applied(owner_client, make_application):
    app = make_application(status="skipped")
    assert owner_client.post(f"/api/applications/{app.id}/mark-applied").status_code == 409  # not saved: as before
    owner_client.put(f"/api/applications/{app.id}/saved", json={"saved": True})
    r = owner_client.post(f"/api/applications/{app.id}/mark-applied")
    assert r.status_code == 200 and r.json()["status"] == "applied"
    assert owner_client.get("/api/review").json()["saved"] == []
