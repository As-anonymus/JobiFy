import random
import re

from jobapp.portals.workday.accounts import generate_password, get_or_create_password, has_password


def test_password_policy_and_keychain_roundtrip(fake_keyring):
    for seed in range(20):
        pw = generate_password(random.Random(seed))
        assert len(pw) == 16
        assert re.search(r"[A-Z]", pw) and re.search(r"[a-z]", pw)
        assert re.search(r"\d", pw) and re.search(r"[!@#$%^&*]", pw)
    assert generate_password() != generate_password()
    assert not has_password("db")
    pw, created = get_or_create_password("db")
    assert created and has_password("db")
    assert fake_keyring[("jobapp", "workday_password:db")] == pw
    assert get_or_create_password("db") == (pw, False)
    assert not has_password("other")


def test_delete_password(fake_keyring):
    from jobapp.portals.workday import accounts
    accounts.get_or_create_password("acme")
    accounts.delete_password("acme")
    assert not accounts.has_password("acme")
    accounts.delete_password("acme")  # missing: no-op
