import os
from functools import lru_cache
from pathlib import Path

import keyring
import keyring.errors
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

KEYRING_SERVICE = os.environ.get("JOBAPP_KEYRING_SERVICE") or "jobapp"  # the installed app has its own
DEFAULT_TZ = "Asia/Kolkata"
REPO_ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    """Data folder without needing the auth settings: JOBAPP_DATA_DIR, else <repo>/data."""
    override = os.environ.get("JOBAPP_DATA_DIR")
    return Path(override) if override else REPO_ROOT / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JOBAPP_")

    owner_email: str = ""  # neither this nor google_client_id: PIN sign-in (jobapp.account)
    data_dir: Path = Field(default_factory=data_dir)
    public_base_url: str = "http://127.0.0.1:8000"
    timezone: str = DEFAULT_TZ
    google_client_id: str = ""
    frontend_dist: Path = Path("frontend/dist")
    scheduler_enabled: bool = True
    resume_path: Path | None = None

    @model_validator(mode="after")
    def _google_needs_its_owner(self):
        if self.google_client_id and not self.owner_email.strip():
            raise ValueError("JOBAPP_OWNER_EMAIL is needed with JOBAPP_GOOGLE_CLIENT_ID")
        return self

    @model_validator(mode="after")
    def _default_resume(self):
        if self.resume_path is None:
            # <data_dir>/resume/resume.pdf, or else the only (first by name) PDF in that folder.
            folder = self.data_dir / "resume"
            self.resume_path = folder / "resume.pdf"
            if not self.resume_path.is_file() and folder.is_dir():
                pdfs = sorted(p for p in folder.glob("*.pdf") if p.is_file())
                if pdfs:
                    self.resume_path = pdfs[0]
        return self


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
    if name in ("gmail_refresh_token", "gmail_app_password") or name.startswith("workday_password:"):
        raise RuntimeError(f"Secret {name!r} not found in keyring")  # Keychain only, no env fallback
    value = os.environ.get(f"JOBAPP_{name.upper()}")
    if value:
        return value
    raise RuntimeError(f"Secret {name!r} not found in keyring or JOBAPP_{name.upper()}")


def has_secret(name: str) -> bool:
    try:
        get_secret(name)
    except RuntimeError:
        return False
    return True


def set_secret(name: str, value: str) -> None:
    try:
        keyring.set_password(KEYRING_SERVICE, name, value)
    except keyring.errors.KeyringError as exc:
        raise RuntimeError("Keychain unavailable") from None


def delete_secret(name: str) -> None:
    """Remove a secret from the keyring; a missing secret is a no-op."""
    try:
        keyring.delete_password(KEYRING_SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass
    except keyring.errors.KeyringError:
        raise RuntimeError("Keychain unavailable") from None
