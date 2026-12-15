import pytest

from jobapp.models import WorkdayCompany


def add_company(session, tenant):
    session.add(WorkdayCompany(name=tenant.title(), careers_url=f"https://{tenant}.wd5.myworkdayjobs.com/Ext",
                               host=f"{tenant}.wd5.myworkdayjobs.com", tenant=tenant, site="Ext"))
    session.commit()


def test_connections_never_leaks_secrets(owner_client, session, fake_keyring, monkeypatch):
    monkeypatch.delenv("JOBAPP_GMAIL_REFRESH_TOKEN", raising=False)
    add_company(session, "acme")
    add_company(session, "globex")
    fake_keyring[("jobapp", "workday_password:acme")] = "SuperSecretPw1!"
    fake_keyring[("jobapp", "gmail_refresh_token")] = "REFRESH-TOKEN-VALUE"
    r = owner_client.get("/api/connections")
    assert r.status_code == 200
    data = r.json()
    assert data["google"] is True and data["gmail"] == {"connected": True, "can_send": False}
    assert sorted(data["workday_tenants"], key=lambda t: t["tenant"]) == [
        {"tenant": "acme", "has_password": True}, {"tenant": "globex", "has_password": False}]
    assert "SuperSecretPw1!" not in r.text and "REFRESH-TOKEN-VALUE" not in r.text


def test_connections_gmail_not_connected(owner_client, fake_keyring, monkeypatch):
    monkeypatch.delenv("JOBAPP_GMAIL_REFRESH_TOKEN", raising=False)
    data = owner_client.get("/api/connections").json()
    assert data["gmail"] == {"connected": False, "can_send": False} and data["workday_tenants"] == []


def test_set_and_delete_secret(fake_keyring):
    from jobapp.config import delete_secret, get_secret, set_secret

    set_secret("x", "v")
    assert get_secret("x") == "v"
    delete_secret("x")
    delete_secret("x")  # missing is a no-op
    assert ("jobapp", "x") not in fake_keyring


def test_secrets_are_keyring_only_no_env_fallback(fake_keyring, monkeypatch):
    from jobapp.config import has_secret

    monkeypatch.setenv("JOBAPP_GMAIL_REFRESH_TOKEN", "from-env")
    monkeypatch.setenv("JOBAPP_WORKDAY_PASSWORD:ACME", "from-env")
    assert not has_secret("gmail_refresh_token") and not has_secret("workday_password:acme")


def test_set_and_delete_secret_backend_errors(monkeypatch):
    import keyring
    import keyring.errors

    from jobapp.config import delete_secret, set_secret

    def boom(*a):
        raise keyring.errors.KeyringError("locked: SECRETVALUE")

    monkeypatch.setattr(keyring, "set_password", boom)
    monkeypatch.setattr(keyring, "delete_password", boom)
    with pytest.raises(RuntimeError, match="Keychain unavailable") as e:
        set_secret("x", "SECRETVALUE")
    assert "SECRETVALUE" not in str(e.value)
    with pytest.raises(RuntimeError, match="Keychain unavailable"):
        delete_secret("x")


# --- Apify ---------------------------------------------------------------------------------------

import logging  # noqa: E402

from jobapp.models import ApifyUsage, AppSettings, PortalState  # noqa: E402
from jobapp.timeutil import now_utc  # noqa: E402


def test_connections_reports_apify(owner_client, session, fake_keyring):
    month = now_utc().strftime("%Y-%m")
    session.add_all([ApifyUsage(month=month, source="linkedin", items=100, usd=1.0),
                     ApifyUsage(month=month, source="careers", items=10, usd=0.23),
                     ApifyUsage(month="2000-01", source="careers", items=1, usd=99.0)])
    session.get(PortalState, "careers").health = "needs_token"
    session.get(PortalState, "careers").last_error = "Apify token missing or invalid"
    session.commit()
    data = owner_client.get("/api/connections").json()["apify"]
    assert data["connected"] is False and data["cap_usd"] == 4.5 and data["used_usd"] == 1.23
    by = {s["portal"]: s for s in data["sources"]}
    assert list(by) == ["linkedin", "careers", "linkedin_posts", "indeed"]
    assert by["linkedin"]["label"] == "LinkedIn" and by["linkedin"]["used_usd"] == 1.0
    assert by["linkedin"]["sub_budget_usd"] == 0.5 and by["linkedin"]["health"] == "ok"
    assert by["careers"]["health"] == "needs_token" and by["careers"]["sub_budget_usd"] == 2.0
    assert set(by["linkedin_posts"]) == {"portal", "label", "used_usd", "sub_budget_usd", "health", "last_error",
                                         "last_scan_at", "next_scan_at"}
    fake_keyring[("jobapp", "apify_token")] = "tok-1"
    assert owner_client.get("/api/connections").json()["apify"]["connected"] is True


def test_put_token_stores_secret_and_never_returns_it(owner_client, session, fake_keyring, caplog):
    for p in ("linkedin", "careers"):
        session.get(PortalState, p).health = "needs_token"
    session.get(PortalState, "linkedin_posts").health = "error"
    session.commit()
    with caplog.at_level(logging.DEBUG):
        r = owner_client.put("/api/connections/apify", json={"token": "tok-SECRET-1"})
        data = owner_client.get("/api/connections").text
    assert r.status_code == 204 and r.content == b""
    assert fake_keyring[("jobapp", "apify_token")] == "tok-SECRET-1"
    assert "tok-SECRET" not in r.text and "tok-SECRET" not in data and "tok-SECRET" not in caplog.text
    session.expire_all()
    assert session.get(PortalState, "linkedin").health == "ok"
    assert session.get(PortalState, "careers").health == "ok"
    assert session.get(PortalState, "linkedin_posts").health == "error"  # only needs_token is reset


def test_delete_token(owner_client, fake_keyring):
    fake_keyring[("jobapp", "apify_token")] = "tok"
    assert owner_client.delete("/api/connections/apify").status_code == 204
    assert ("jobapp", "apify_token") not in fake_keyring
    assert owner_client.delete("/api/connections/apify").status_code == 204


def test_token_rejected_when_empty(owner_client, fake_keyring, caplog):
    for body in ({"token": ""}, {"token": "   "}, {}):
        assert owner_client.put("/api/connections/apify", json=body).status_code == 422
    long = "tok" + "x" * 200
    r = owner_client.put("/api/connections/apify", json={"token": long})
    assert r.status_code == 422 and long not in r.text and long not in caplog.text
    assert ("jobapp", "apify_token") not in fake_keyring
    assert owner_client.put("/api/connections/apify", json={"token": "t" * 200}).status_code == 204


def test_cap_bounds(owner_client, session):
    for ok in (0, 0.0, 3.25, 5, 5.0):
        assert owner_client.put("/api/connections/apify/cap", json={"cap_usd": ok}).status_code == 204
    session.expire_all()
    assert session.get(AppSettings, 1).apify_cap_usd == 5.0
    for bad in (-0.01, 5.01, "x", None):
        assert owner_client.put("/api/connections/apify/cap", json={"cap_usd": bad}).status_code == 422
    assert owner_client.get("/api/connections").json()["apify"]["cap_usd"] == 5.0


def test_routes_owner_only(client):
    assert client.get("/api/connections").status_code in (401, 403)
    assert client.put("/api/connections/apify", json={"token": "t"}).status_code in (401, 403)
    assert client.delete("/api/connections/apify").status_code in (401, 403)
    assert client.put("/api/connections/apify/cap", json={"cap_usd": 1}).status_code in (401, 403)
