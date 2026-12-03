"""Public facade of the calendar module."""

from app.modules.calendar.models import Notification
from app.modules.calendar.service import notify, send_reminders, to_email

__all__ = ["Notification", "notify", "send_reminders", "to_email"]
