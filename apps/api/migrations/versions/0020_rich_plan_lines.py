"""Weekly reports hold rich text: "What I did" and each plan line are HTML, cleaned by the API (app/core/rich_text.py).

Plan lines get more room than the 500 characters of plain text. Text saved before is turned into HTML once here,
escaped, so everything stored can be shown as HTML: "What I did" becomes paragraphs (line breaks kept), plan lines
become escaped text.

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-13 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ESCAPED = "replace(replace(replace({col}, '&', '&amp;'), '<', '&lt;'), '>', '&gt;')"
# Already HTML from the editor (saved before this migration ran on a development database): left alone.
FROM_EDITOR = "{col} ~ '^<(p|ul|ol|h3|h4|blockquote|pre|hr)[ >/]'"


def upgrade() -> None:
    op.alter_column("work_report_plans", "text", type_=sa.String(2000), existing_type=sa.String(500))
    # Plan lines were always plain text until now.
    op.execute(f"UPDATE work_report_plans SET text = {ESCAPED.format(col='text')}")
    # Blank lines split paragraphs; single line breaks stay as <br>. (A plain '' string: the regex keeps its \s.)
    escaped = ESCAPED.format(col="trim(replace(done, E'\\r', ''))")
    paragraphs = f"regexp_replace({escaped}, '\\n(\\s*\\n)+', '</p><p>', 'g')"
    op.execute(
        f"""
        UPDATE work_reports
        SET done = '<p>' || replace({paragraphs}, E'\\n', '<br>') || '</p>'
        WHERE trim(done) <> '' AND NOT ({FROM_EDITOR.format(col="done")})
        """
    )


def downgrade() -> None:
    op.execute("UPDATE work_report_plans SET text = left(text, 500)")
    op.alter_column("work_report_plans", "text", type_=sa.String(500), existing_type=sa.String(2000))
