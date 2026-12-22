import json
import os

import pytest

from jobapp.account import Account, AccountError, Locked


@pytest.fixture
def account(tmp_path):
    clock = [1000.0]
    a = Account(tmp_path / "data", clock=lambda: clock[0])
    a.now = clock
    a.create("asha@example.com", "482913")
    return a


def test_the_pin_is_never_stored(account):
    text = account.path.read_text()
    assert "482913" not in text and account.email == "asha@example.com"
    if os.name == "posix":
        assert account.path.stat().st_mode & 0o077 == 0
    assert account.verify("482913") and not account.verify("482914")


@pytest.mark.parametrize("pin", ["1234", "abcdef", "111111", "123456", "987654", "1234567890123", "", "٤٨٢٩١٣"])
def test_weak_pins_are_refused(tmp_path, pin):
    with pytest.raises(AccountError):
        Account(tmp_path).create("a@example.com", pin)
    assert not Account(tmp_path).exists()


def test_it_is_set_up_only_once(account):
    with pytest.raises(AccountError, match="already"):
        account.create("other@example.com", "739164")
    account.path.write_text("broken")
    assert account.exists()


def test_wrong_tries_lock_for_longer_each_time_and_survive_a_restart(account):
    for _ in range(5):
        assert not account.verify("000001")
    again = Account(account.path.parent, clock=lambda: account.now[0])
    with pytest.raises(Locked, match="1 minute"):
        again.verify("482913")  # even the right one waits
    account.now[0] += 61
    assert not again.verify("000001")
    account.now[0] += 61
    with pytest.raises(Locked):
        again.verify("482913")
    account.now[0] += 60
    assert again.verify("482913")
    assert "fails" not in json.loads(account.path.read_text()) and again.verify("482913")


def test_a_clock_set_back_does_not_lock_for_good(account):
    for _ in range(5):
        account.verify("000001")
    account.now[0] -= 10_000_000
    assert account.verify("482913")


def test_changing_the_pin(account):
    before = account.version
    with pytest.raises(AccountError, match="wrong"):
        account.change("000001", "739164")
    account.change("482913", "739164")
    assert account.verify("739164") and not account.verify("482913")
    assert account.version != before and account.email == "asha@example.com"
