"""Mailbox passwords are stored encrypted with ERP_MAIL_SECRET_KEY (core/config.py), never in plain text."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import ValidationFailed

DEV_KEY = "dev-only-mail-key-do-not-use-in-production"


def _fernet() -> Fernet:
    s = get_settings()
    secret = s.mail_secret_key or (DEV_KEY if s.env != "prod" else "")
    if not secret:
        raise ValidationFailed("Mail isn't set up on the server yet: ERP_MAIL_SECRET_KEY is missing")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def encrypt(password: str) -> bytes:
    return _fernet().encrypt(password.encode())


class KeyChanged(Exception):
    """The password was saved with a different ERP_MAIL_SECRET_KEY: the mailbox needs connecting again."""


def decrypt(token: bytes) -> str:
    try:
        return _fernet().decrypt(token).decode()
    except InvalidToken as exc:
        raise KeyChanged() from exc
