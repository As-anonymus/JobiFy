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
    assert data["google"] is True and data["gmail"] == {"connected": True}
    assert sorted(data["workday_tenants"], key=lambda t: t["tenant"]) == [
        {"tenant": "acme", "has_password": True}, {"tenant": "globex", "has_password": False}]
    assert "SuperSecretPw1!" not in r.text and "REFRESH-TOKEN-VALUE" not in r.text


def test_connections_gmail_not_connected(owner_client, fake_keyring, monkeypatch):
    monkeypatch.delenv("JOBAPP_GMAIL_REFRESH_TOKEN", raising=False)
    data = owner_client.get("/api/connections").json()
    assert data["gmail"] == {"connected": False} and data["workday_tenants"] == []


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
