"""Public facade of the attachments module."""

from app.modules.attachments.service import register_entity
from app.modules.attachments.storage import get_storage

__all__ = ["get_storage", "register_entity"]
