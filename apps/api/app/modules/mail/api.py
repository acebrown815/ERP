"""Public facade of the mail module."""

from app.modules.mail.alerts import email_due
from app.modules.mail.service import sync_all
from app.modules.mail.watch import watch_loop

__all__ = ["email_due", "sync_all", "watch_loop"]
