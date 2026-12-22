import pytest
from sqlalchemy.orm import Session

from jobapp import config, workday_accounts as wa
from jobapp.models import WorkdayCompany

HOST = "acme.wd5.myworkdayjobs.com"
SECRET = "Pa ss-w0rd!"


@pytest.fixture
def company(engine):
    with Session(engine) as s:
        s.add(WorkdayCompany(name="Acme", careers_url=f"https://{HOST}/Jobs", host=HOST, tenant="acme", site="Jobs"))
        wa.note(s, "acme", wa.REFUSED)
        s.commit()


def test_saving_a_password_clears_the_refusal_and_never_returns_it(owner_client, company, fake_keyring):
    row = owner_client.get("/api/workday/companies").json()[0]
    assert (row["account"], row["waiting"], row["sign_in_url"]) == ("refused", 0, f"https://{HOST}/Jobs/login")
    r = owner_client.put("/api/workday/accounts/acme/password", json={"password": SECRET})
    assert r.status_code == 204 and r.text == ""
    assert config.get_secret("workday_password:acme") == SECRET  # exactly as typed, spaces included
    listed = owner_client.get("/api/workday/companies")
    assert listed.json()[0]["account"] == "saved" and SECRET not in listed.text


@pytest.mark.parametrize("bad", ["", "x" * 300])
def test_a_bad_password_is_not_saved_or_echoed(owner_client, company, fake_keyring, bad):
    r = owner_client.put("/api/workday/accounts/acme/password", json={"password": bad})
    assert r.status_code == 422 and "xxx" not in r.text
    assert not config.has_secret("workday_password:acme")


def test_unknown_company(owner_client, fake_keyring):
    assert owner_client.put("/api/workday/accounts/nope/password", json={"password": "x"}).status_code == 404
    assert owner_client.post("/api/workday/accounts/nope/review").status_code == 404


def test_put_back_reports_how_many(owner_client, company, fake_keyring):
    assert owner_client.post("/api/workday/accounts/acme/review").json() == {"count": 0}


def test_only_the_owner(client):
    assert client.put("/api/workday/accounts/acme/password", json={"password": "x"}).status_code == 401
