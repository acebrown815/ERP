"""Mail: each person's own mailbox, copied from the mail server (IMAP) so it can be listed and searched quickly.

The server stays the source of truth: reading, flagging, moving and deleting happen there too, and every sync
brings the copy back in line with it. A mailbox belongs to one sign-in and nobody else can read it, administrators
included.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, Integer, LargeBinary, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Authored, Base, Timestamps, UUIDPk

ACCOUNT_STATUSES = ("syncing", "ok", "error")
FOLDER_ROLES = ("inbox", "sent", "drafts", "trash", "junk", "archive")


class MailAccount(UUIDPk, Timestamps, Base):
    __tablename__ = "mail_accounts"
    __table_args__ = (
        CheckConstraint(f"status IN {ACCOUNT_STATUSES}", name="status_valid"),
        Index("uq_mail_accounts_user", "user_id", unique=True),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(254))
    display_name: Mapped[str] = mapped_column(String(200))
    username: Mapped[str] = mapped_column(String(254))  # the mail server sign-in, usually the address
    password_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(10), default="syncing")
    last_error: Mapped[str | None] = mapped_column(Text)
    last_synced_at: Mapped[datetime | None]
    signature: Mapped[str] = mapped_column(Text, default="", server_default="")


class MailFolder(UUIDPk, Base):
    __tablename__ = "mail_folders"
    __table_args__ = (
        CheckConstraint(f"role IS NULL OR role IN {FOLDER_ROLES}", name="role_valid"),
        Index("uq_mail_folders_account_path", "account_id", "path", unique=True),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mail_accounts.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(String(500))  # the server's name for it
    name: Mapped[str] = mapped_column(String(200))  # for display
    role: Mapped[str | None] = mapped_column(String(10))
    uidvalidity: Mapped[int | None] = mapped_column(BigInteger)
    # Messages older than this were left on the server when the mailbox was connected (only the newest are copied).
    floor_uid: Mapped[int | None] = mapped_column(BigInteger)
    unread: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    synced_at: Mapped[datetime | None]


class MailMessage(UUIDPk, Base):
    __tablename__ = "mail_messages"
    __table_args__ = (
        Index("uq_mail_messages_folder_uid", "folder_id", "uid", unique=True),
        Index("ix_mail_messages_folder_date", "folder_id", text("sent_at DESC")),
        Index("ix_mail_messages_account_thread", "account_id", "thread_key"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mail_accounts.id", ondelete="CASCADE"))
    folder_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mail_folders.id", ondelete="CASCADE"))
    uid: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[str | None] = mapped_column(String(998))
    in_reply_to: Mapped[str | None] = mapped_column(String(998))
    references: Mapped[str | None] = mapped_column(Text)
    thread_key: Mapped[str] = mapped_column(String(998))
    subject: Mapped[str] = mapped_column(Text, default="")
    from_name: Mapped[str] = mapped_column(String(300), default="")
    from_addr: Mapped[str] = mapped_column(String(320), default="")
    to_addrs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    cc_addrs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    bcc_addrs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")
    reply_to: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    sent_at: Mapped[datetime]
    seen: Mapped[bool] = mapped_column(default=False)
    flagged: Mapped[bool] = mapped_column(default=False)
    answered: Mapped[bool] = mapped_column(default=False)
    size: Mapped[int] = mapped_column(Integer, default=0)
    snippet: Mapped[str] = mapped_column(String(300), default="")
    body_text: Mapped[str] = mapped_column(Text, default="")
    body_html: Mapped[str] = mapped_column(Text, default="")  # already cleaned (parse.py)
    attachments: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)


class MailSender(UUIDPk, Authored, Base):
    """The mailbox notification emails are sent from (Settings -> Notifications). Single row. It signs in as
    `username` (e.g. admin@chonryong.com) and sends as `from_address`, which may be an alias of it
    (notifications@chonryong.com). The password is stored encrypted (crypto.py) and never returned."""

    __tablename__ = "mail_sender"
    __table_args__ = (CheckConstraint("singleton", name="singleton_true"),)

    singleton: Mapped[bool] = mapped_column(default=True, unique=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    from_address: Mapped[str] = mapped_column(String(254))
    from_name: Mapped[str] = mapped_column(String(200), default="")
    username: Mapped[str] = mapped_column(String(254))
    password_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    last_sent_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    last_error_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(default=1)


class NotificationEmailPrefs(Base):
    """Which notifications one person gets by email too: {kind group: on/off}, only the ones they changed; the
    rest follow alerts.GROUPS' defaults."""

    __tablename__ = "notification_email_prefs"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    groups: Mapped[dict[str, bool]] = mapped_column(JSONB, default=dict)
