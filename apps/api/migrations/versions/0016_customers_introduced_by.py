"""customers can be introduced by another customer (a broker): parties.introduced_by_party_id

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-09 21:00:00.000000

Organizations were used to group a broker with the customers they brought in. Where an organization is named after one
of its own customers (the broker), the other customers in it are marked as introduced by that customer. Other groups
are left for an administrator to set by hand.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("parties", sa.Column("introduced_by_party_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_parties_introduced_by_party_id_parties"),
        "parties",
        "parties",
        ["introduced_by_party_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_parties_not_self_introduced"),
        "parties",
        "introduced_by_party_id IS NULL OR introduced_by_party_id <> id",
    )
    op.create_index("ix_parties_introduced_by", "parties", ["introduced_by_party_id"])
    op.execute(
        """
        UPDATE parties AS member
        SET introduced_by_party_id = broker.id
        FROM organizations AS org
        JOIN parties AS broker
          ON broker.organization_id = org.id
         AND broker.kind = 'customer'
         AND lower(trim(broker.name)) = lower(trim(org.legal_name))
        WHERE member.organization_id = org.id
          AND member.kind = 'customer'
          AND member.id <> broker.id
          AND member.introduced_by_party_id IS NULL
        """
    )


def downgrade() -> None:
    op.drop_index("ix_parties_introduced_by", table_name="parties")
    op.drop_constraint(op.f("ck_parties_not_self_introduced"), "parties", type_="check")
    op.drop_constraint(op.f("fk_parties_introduced_by_party_id_parties"), "parties", type_="foreignkey")
    op.drop_column("parties", "introduced_by_party_id")
