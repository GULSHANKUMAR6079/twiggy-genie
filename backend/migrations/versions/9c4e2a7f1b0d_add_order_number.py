"""add_order_number

Revision ID: 9c4e2a7f1b0d
Revises: 8b3c1f4d9a2e
Create Date: 2026-12-26 13:00:00.000000
"""

import secrets
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c4e2a7f1b0d"
down_revision: str | None = "8b3c1f4d9a2e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _generate_unique_order_number(used: set[str]) -> str:
    """Generate a non-sequential TG-XXXXX (falling back to 6 digits if dense) unique within `used`."""
    for attempt in range(24):
        digits = 5 if attempt < 16 else 6
        lower = 10 ** (digits - 1)
        candidate = f"TG-{lower + secrets.randbelow(9 * lower)}"
        if candidate not in used:
            used.add(candidate)
            return candidate
    raise RuntimeError("Unable to allocate a unique public order_number during migration backfill")


def upgrade() -> None:
    # 1. Add nullable column first so existing production orders upgrade safely without locking/failing
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(sa.Column("order_number", sa.String(length=16), nullable=True))

    # 2. Backfill every existing order with a unique non-sequential public Order Number
    #    while preserving every existing internal UUID primary key (`orders.id`).
    conn = op.get_bind()
    orders_tbl = sa.table(
        "orders",
        sa.column("id", sa.String(length=36)),
        sa.column("order_number", sa.String(length=16)),
    )
    rows = conn.execute(sa.select(orders_tbl.c.id, orders_tbl.c.order_number)).fetchall()
    used_numbers: set[str] = {r[1] for r in rows if r[1]}
    for order_id, existing_num in rows:
        if not existing_num:
            new_num = _generate_unique_order_number(used_numbers)
            conn.execute(
                orders_tbl.update()
                .where(orders_tbl.c.id == order_id)
                .values(order_number=new_num)
            )

    # 3. Enforce NOT NULL and uniqueness constraint (unique constraint creates the backing B-tree index)
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.alter_column(
            "order_number",
            existing_type=sa.String(length=16),
            nullable=False,
        )
        batch_op.create_unique_constraint("uq_orders_order_number", ["order_number"])


def downgrade() -> None:
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_constraint("uq_orders_order_number", type_="unique")
        batch_op.drop_column("order_number")
