"""GitHub tokens marked invalid by a blocked repository: working again

GitHub answers HTTP 403 "Repository access blocked" for a repository it took down for its terms. That was read as the
token being refused, and as the developer was retried with each next token, every token was marked invalid in turn
(github.py now skips such a repository). The tokens themselves work: they're switched back on. One really refused
is marked invalid again by its next request.

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-03 18:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0047"
down_revision: str | None = "0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE github_tokens SET status = 'ok', last_error = NULL "
        "WHERE status = 'invalid' AND last_error = 'GitHub refused this request with the token (HTTP 403)'"
    )


def downgrade() -> None:
    pass  # which ones were switched back on isn't kept
