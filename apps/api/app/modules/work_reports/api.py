"""Public facade of the work_reports module."""

from app.modules.work_reports.service import Signal, send_reminders, watch_signals

__all__ = ["Signal", "send_reminders", "watch_signals"]
