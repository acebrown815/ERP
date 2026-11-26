"""Encryption for credentials kept in the database (GitHub tokens; Mail derives its key from this one too): Fernet.

The key, in order:
1. ERP_SECRETS_KEY, when set (any long random string; it is hashed into a Fernet key).
2. In production otherwise: a random key the server makes once and keeps in ERP_SECRETS_DIR (its own Docker volume,
   which the app's backups leave out, so a database dump or backup alone never holds a usable token).
3. Dev and tests: a fixed key, so a fresh checkout works.

Losing or changing the key makes the stored secrets unreadable: people add their tokens again.
"""

import base64
import contextlib
import hashlib
import os
import secrets as random
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import ValidationFailed

DEV_KEY = "erp-dev-secrets-key-not-for-production"
KEY_FILE = "secrets.key"


class SecretUnreadable(Exception):
    """Stored with another key (or damaged)."""


@lru_cache
def _server_key(directory: str) -> str:
    """The key kept in `directory`, made on first use. The API and the worker may both get here at once: the key is
    written to a temporary file and linked into place, so exactly one wins and the other reads the winner's."""
    folder = Path(directory)
    path = folder / KEY_FILE
    try:
        if not path.exists():
            folder.mkdir(parents=True, exist_ok=True)
            tmp = folder / f".{KEY_FILE}.{os.getpid()}.tmp"
            tmp.write_text(random.token_urlsafe(48))
            tmp.chmod(0o600)
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass  # the other process made it first
            finally:
                with contextlib.suppress(OSError):
                    tmp.unlink()
        key = path.read_text().strip()
    except OSError as e:
        raise ValidationFailed(
            f"The server can't keep its encryption key in {directory} ({type(e).__name__}). Ask the admin."
        ) from e
    if not key:
        raise ValidationFailed(f"The encryption key file in {directory} is empty. Ask the admin.")
    return key


def key_text() -> str:
    """The key in use (see above): ERP_SECRETS_KEY, else the server's own, else the fixed one for dev and tests."""
    settings = get_settings()
    if settings.secrets_key:
        return settings.secrets_key
    return _server_key(settings.secrets_dir) if settings.env == "prod" else DEV_KEY


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key_text().encode()).digest()))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as e:
        raise SecretUnreadable("stored with a different encryption key") from e
