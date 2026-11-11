"""Registrations this module makes with shared services at startup."""

from app.modules.auth import api as auth
from app.modules.mail import service


def setup() -> None:
    # Staff at ERP_MAIL_LOGIN_DOMAIN sign in with their mailbox password, and their mailbox connects by itself.
    auth.use_mailbox_sign_in(service.sign_in_check)
