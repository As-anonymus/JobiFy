"""Sign-in without Google: the owner's email and a PIN, kept in <data>/account.json (the PIN only as a salted hash).

Used when neither JOBAPP_OWNER_EMAIL nor JOBAPP_GOOGLE_CLIENT_ID is set: the installed app. Forgot the PIN: delete
account.json on the computer and open JobiFy there; jobs, answers and resumes are not in that file."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

FREE_TRIES = 5
FIRST_WAIT_S, LONGEST_WAIT_S = 60, 3600
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class AccountError(Exception):
    """Something the owner can correct; the message is shown as it is."""


class Locked(Exception):
    def __init__(self, seconds: int):
        super().__init__(f"Too many wrong tries. Try again in {_words(seconds)}.")
        self.seconds = seconds


def _words(seconds: int) -> str:
    minutes = max(1, -(-seconds // 60))
    return f"{minutes} minute{'s' if minutes > 1 else ''}"


def _hash(pin: str, salt: str) -> str:
    return hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def check_pin(pin: str) -> None:
    if not re.fullmatch(r"[0-9]{6,12}", pin):
        raise AccountError("Choose a PIN of 6 to 12 digits")
    steps = {(int(b) - int(a)) % 10 for a, b in zip(pin, pin[1:])}
    if len(steps) == 1 and steps <= {0, 1, 9}:  # 111111, 123456, 987654
        raise AccountError("That PIN is too easy to guess")


class Account:
    def __init__(self, data_dir: Path, clock: Callable[[], float] = time.time):
        self.path = data_dir / "account.json"
        self._clock = clock
        self._lock = threading.Lock()

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)

    @property
    def email(self) -> str:
        return str(self._read().get("email", ""))

    @property
    def version(self) -> str:
        """Changes with the PIN, so every other signed-in device has to sign in again."""
        return str(self._read().get("version", ""))

    def exists(self) -> bool:
        return self.path.exists()  # an unreadable file is still an account: never set up over it

    def create(self, email: str, pin: str) -> None:
        email = email.strip()
        if not _EMAIL.fullmatch(email) or len(email) > 200:
            raise AccountError("Enter your email address")
        check_pin(pin)
        with self._lock:
            if self.exists():
                raise AccountError("JobiFy is already set up. Sign in with your PIN.")
            self._save(email, pin)

    def _save(self, email: str, pin: str) -> None:
        salt = secrets.token_hex(16)
        self._write({"email": email, "salt": salt, "pin": _hash(pin, salt), "version": secrets.token_hex(8)})

    def verify(self, pin: str) -> bool:
        """Is this the PIN? After FREE_TRIES wrong ones each further try has to wait, longer every time. The count
        is in the file, so restarting JobiFy doesn't reset it."""
        with self._lock:
            return self._verify(pin)

    def _verify(self, pin: str) -> bool:
        data = self._read()
        if not data.get("pin"):
            return False
        now, until = self._clock(), float(data.get("locked_until", 0))
        if now < until <= now + LONGEST_WAIT_S:  # a clock set back can't lock the owner out for good
            raise Locked(math.ceil(until - now))
        if hmac.compare_digest(_hash(pin[:64], data["salt"]), data["pin"]):
            if data.pop("fails", 0) or data.pop("locked_until", 0):
                data.pop("locked_until", None)
                self._write(data)
            return True
        data["fails"] = int(data.get("fails", 0)) + 1
        if data["fails"] >= FREE_TRIES:
            data["locked_until"] = now + min(FIRST_WAIT_S * 2 ** min(data["fails"] - FREE_TRIES, 10), LONGEST_WAIT_S)
        self._write(data)
        return False

    def change(self, old: str, new: str) -> None:
        check_pin(new)
        with self._lock:
            if not self._verify(old):
                raise AccountError("The current PIN is wrong")
            self._save(self._read()["email"], new)
