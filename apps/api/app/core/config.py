from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ERP_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+asyncpg://erp:erp@127.0.0.1:54329/erp"
    db_pool_size: int = 10
    # Tests use NullPool so connections never outlive their event loop.
    db_null_pool: bool = False

    session_cookie_name: str = "erp_session"
    csrf_cookie_name: str = "erp_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    cookie_secure: bool = False
    session_idle_minutes: int = 12 * 60
    session_absolute_hours: int = 7 * 24

    # Failed sign-ins are counted per email + address, so someone else guessing can't lock the real user out.
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    login_ip_max_failures: int = 20  # one address, any accounts
    login_account_max_failures: int = 50  # one account, any addresses, since its last successful sign-in
    password_min_length: int = 10
    # Test-only: cheap Argon2 parameters. Never enable in production.
    fast_password_hashing: bool = False

    attachments_dir: str = "./var/attachments"
    attachments_max_bytes: int = 25 * 1024 * 1024

    backups_dir: str = "./var/backups"
    backups_keep_days: int = 14  # nightly automatic backups only; others stay until deleted
    backups_max_upload_bytes: int = 2 * 1024 * 1024 * 1024

    # Mail (Mail in the menu): each person's own mailbox, read over IMAP and sent over SMTP. The server is fixed
    # here, not chosen by users, so the ERP only ever connects to the company's mail provider.
    mail_backend: Literal["imap", "fake"] = "imap"  # "fake": an in-memory server, for tests only
    mail_imap_host: str = "mail.privateemail.com"
    mail_imap_port: int = 993
    mail_smtp_host: str = "mail.privateemail.com"
    mail_smtp_port: int = 465  # SSL
    mail_timeout_seconds: int = 30
    # Encrypts the mailbox passwords stored in the database. Required in production; keep it with the backups,
    # since a restored database can't use the saved passwords without it.
    mail_secret_key: str = ""
    mail_sync_seconds: int = 120
    mail_initial_messages: int = 200  # per folder, when a mailbox is first connected
    mail_max_send_bytes: int = 20 * 1024 * 1024
    # Staff with an address at this domain sign in to the ERP with their mailbox password, checked by the mail
    # server, and their mailbox connects by itself. Empty: off (set it once everyone's mailbox exists).
    mail_login_domain: str = ""

    # The site's own address (https://chonryong.com), for links in the emails it sends. Empty: no links.
    public_url: str = ""
    # Where the website's contact form sends inquiries, using the notification sender's mailbox (Settings ->
    # Notifications), with Reply-To set to the visitor. "inbox": put them straight into that mailbox's Inbox over IMAP,
    # for when contact_email is an alias of the same mailbox (mail from a mailbox to itself may never show up).
    # "email": send them to contact_email over SMTP, for when it is a mailbox of its own.
    contact_email: str = "contact@chonryong.com"
    contact_delivery: Literal["inbox", "email"] = "inbox"
    contact_max_per_hour: int = 5  # per visitor IP address

    log_json: bool = False
    log_level: str = "INFO"

    worker_poll_seconds: float = 1.0
    worker_batch_size: int = 50

    # Encrypts credentials kept in the database (GitHub tokens; app/core/secrets.py). Optional: without it, production
    # makes a random key once and keeps it in secrets_dir (its own volume, not in the backups).
    secrets_key: str = ""
    secrets_dir: str = "./var/secrets"


@lru_cache
def get_settings() -> Settings:
    return Settings()
