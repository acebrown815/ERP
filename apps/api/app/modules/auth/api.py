"""Public facade of the auth module."""

from app.modules.auth.deps import CurrentUser, current_user, require, require_any, user_grants
from app.modules.auth.service import (
    MailboxVerdict,
    active_user_ids,
    confirm_password,
    create_user,
    get_user,
    get_user_by_email,
    password_from_mailbox,
    use_mailbox_sign_in,
)
from app.modules.auth.sorting import user_name_sql

__all__ = [
    "CurrentUser",
    "MailboxVerdict",
    "active_user_ids",
    "confirm_password",
    "create_user",
    "current_user",
    "get_user",
    "get_user_by_email",
    "password_from_mailbox",
    "require",
    "require_any",
    "use_mailbox_sign_in",
    "user_grants",
    "user_name_sql",
]
