"""Mailbox passwords are stored encrypted, never in plain text.

The key: ERP_MAIL_SECRET_KEY when set; otherwise one derived from the server's own key (core/secrets.py: made once on
the server and kept in its `secrets` volume, outside the backups), so nothing has to be set up by hand. Losing it costs
little: a saved password that can't be read is saved again at the person's next sign-in with their mailbox password.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core import secrets
from app.core.config import get_settings


def _fernet() -> Fernet:
    secret = get_settings().mail_secret_key or f"mail:{secrets.key_text()}"
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def encrypt(password: str) -> bytes:
    return _fernet().encrypt(password.encode())


class KeyChanged(Exception):
    """The password was saved with a different key: the mailbox needs connecting again (signing in does it)."""


def decrypt(token: bytes) -> str:
    try:
        return _fernet().decrypt(token).decode()
    except InvalidToken as exc:
        raise KeyChanged() from exc
