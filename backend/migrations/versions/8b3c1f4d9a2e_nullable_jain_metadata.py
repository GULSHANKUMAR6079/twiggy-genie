"""nullable_jain_metadata

Revision ID: 8b3c1f4d9a2e
Revises: 6613203521bb
Create Date: 2026-12-25 16:25:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8b3c1f4d9a2e"
down_revision: str | None = "6613203521bb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Preserve all existing known boolean values; add explicit jain_known flag
    # defaulted to TRUE for existing rows and allow NULL jain_friendly to
    # represent unknown/uncertain Jain metadata conservatively.
    with op.batch_alter_table("dishes", schema=None) as batch_op:
        batch_op.alter_column(
            "jain_friendly",
            existing_type=sa.Boolean(),
            nullable=True,
        )
        batch_op.add_column(
            sa.Column(
                "jain_known",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )

    with op.batch_alter_table("order_items", schema=None) as batch_op:
        batch_op.alter_column(
            "jain_friendly",
            existing_type=sa.Boolean(),
            nullable=True,
        )


def downgrade() -> None:
    # Safely coalesce unknown (NULL) Jain metadata to False before restoring NOT NULL.
    dishes_tbl = sa.table("dishes", sa.column("jain_friendly", sa.Boolean()))
    order_items_tbl = sa.table("order_items", sa.column("jain_friendly", sa.Boolean()))
    op.execute(dishes_tbl.update().where(dishes_tbl.c.jain_friendly.is_(None)).values(jain_friendly=False))
    op.execute(order_items_tbl.update().where(order_items_tbl.c.jain_friendly.is_(None)).values(jain_friendly=False))

    with op.batch_alter_table("order_items", schema=None) as batch_op:
        batch_op.alter_column(
            "jain_friendly",
            existing_type=sa.Boolean(),
            nullable=False,
        )

    with op.batch_alter_table("dishes", schema=None) as batch_op:
        batch_op.drop_column("jain_known")
        batch_op.alter_column(
            "jain_friendly",
            existing_type=sa.Boolean(),
            nullable=False,
        )
