"""Encryption for credentials kept in the database (GitHub tokens): Fernet, keyed by ERP_SECRETS_KEY.

Production must set ERP_SECRETS_KEY (any long random string; it is hashed into a Fernet key). Dev and tests fall back
to a fixed key so a fresh checkout works. Changing the key makes the stored secrets unreadable: people re-enter them.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import ValidationFailed

DEV_KEY = "erp-dev-secrets-key-not-for-production"


class SecretUnreadable(Exception):
    """Stored with another ERP_SECRETS_KEY (or damaged)."""


def _fernet() -> Fernet:
    settings = get_settings()
    key = settings.secrets_key
    if not key:
        if settings.env == "prod":
            raise ValidationFailed("The server has no ERP_SECRETS_KEY set, so it can't store secrets. Ask the admin.")
        key = DEV_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as e:
        raise SecretUnreadable("stored with a different ERP_SECRETS_KEY") from e
