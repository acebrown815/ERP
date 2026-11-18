"""Public facade of the work_reports module."""

from app.modules.work_reports.mentions import (
    Refs,
    WorkSeen,
    add_not_client,
    not_clients,
    project_customers,
    read_pending,
    refs,
    remove_not_client,
    work_seen,
)
from app.modules.work_reports.models import NotClientName
from app.modules.work_reports.service import (
    ProjectTime,
    Signal,
    send_reminders,
    split_week,
    time_by_project,
    watch_signals,
)

__all__ = [
    "NotClientName",
    "ProjectTime",
    "Refs",
    "Signal",
    "WorkSeen",
    "add_not_client",
    "not_clients",
    "project_customers",
    "read_pending",
    "refs",
    "remove_not_client",
    "send_reminders",
    "split_week",
    "time_by_project",
    "watch_signals",
    "work_seen",
]
