"""Per-tenant Workday account passwords, kept only in the Keychain (never logged)."""
import secrets
import string

from jobapp.config import delete_secret, get_secret, has_secret, set_secret

SPECIAL = "!@#$%^&*"
LENGTH = 16


def _key(tenant: str) -> str:
    return f"workday_password:{tenant}"


def generate_password(rng=secrets.SystemRandom()) -> str:
    pools = (string.ascii_uppercase, string.ascii_lowercase, string.digits, SPECIAL)
    chars = [rng.choice(p) for p in pools]
    allowed = "".join(pools)
    chars += [rng.choice(allowed) for _ in range(LENGTH - len(chars))]
    rng.shuffle(chars)
    return "".join(chars)


def has_password(tenant: str) -> bool:
    return has_secret(_key(tenant))


def get_or_create_password(tenant: str) -> tuple[str, bool]:
    if has_password(tenant):
        return get_secret(_key(tenant)), False
    password = generate_password()
    set_secret(_key(tenant), password)
    return password, True


def set_password(tenant: str, password: str) -> None:
    """The owner's own password for this company (they reset it, or had an account already)."""
    set_secret(_key(tenant), password)


def delete_password(tenant: str) -> None:
    """Forget a tenant's password (an account creation that Workday refused); missing is a no-op."""
    delete_secret(_key(tenant))
