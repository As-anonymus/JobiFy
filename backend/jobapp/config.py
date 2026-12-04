import os
from functools import lru_cache
from pathlib import Path

import keyring
import keyring.errors
from pydantic_settings import BaseSettings, SettingsConfigDict

KEYRING_SERVICE = "jobapp"
DEFAULT_TZ = "Asia/Kolkata"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JOBAPP_")

    owner_email: str
    data_dir: Path = Path("data")
    public_base_url: str = "http://127.0.0.1:8000"
    timezone: str = DEFAULT_TZ
    google_client_id: str = ""
    frontend_dist: Path = Path("frontend/dist")
    scheduler_enabled: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()


def get_secret(name: str) -> str:
    """Look up a secret in the keyring, falling back to env JOBAPP_<NAME>."""
    try:
        value = keyring.get_password(KEYRING_SERVICE, name)
    except keyring.errors.KeyringError:  # includes NoKeyringError (no backend)
        value = None
    if value:
        return value
    value = os.environ.get(f"JOBAPP_{name.upper()}")
    if value:
        return value
    raise RuntimeError(f"Secret {name!r} not found in keyring or JOBAPP_{name.upper()}")
