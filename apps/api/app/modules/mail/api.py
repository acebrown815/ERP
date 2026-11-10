"""Public facade of the mail module."""

from app.modules.mail.service import sync_all

__all__ = ["sync_all"]
