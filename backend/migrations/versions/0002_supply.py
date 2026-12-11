"""Supply: inventory balances, inventory ledger, receipts, receipt history.

Revision ID: 0002_supply
Revises: 0001_catalog
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0002_supply"
down_revision = "0001_catalog"
branch_labels = None
depends_on = None

TABLE_OPTS = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci")
NOW = sa.text("CURRENT_TIMESTAMP(6)")
NOW_ON_UPDATE = sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)")

RECEIPT_STATUS = ("PLANNED", "IN_TRANSIT", "RECEIVED", "CANCELED")


def dt() -> mysql.DATETIME:
    return mysql.DATETIME(fsp=6)


def upgrade() -> None:
    # Current stock per SKU and location. Rows are created on first use
    # (INSERT ... ON DUPLICATE KEY UPDATE). Changed only together with an
    # inventory_ledger row (on_hand) or a shipment (hard_reserved).
    op.create_table(
        "inventory_balances",
        sa.Column("sku_id", sa.BigInteger, sa.ForeignKey("skus.id", name="fk_invbal_sku"), primary_key=True),
        sa.Column("location_id", sa.BigInteger, sa.ForeignKey("locations.id", name="fk_invbal_location"),
                  primary_key=True),
        sa.Column("on_hand", sa.Integer, nullable=False, server_default="0"),
        sa.Column("hard_reserved", sa.Integer, nullable=False, server_default="0",
                  comment="Sum of RELEASED shipment qty; never reassigned by the engine"),
        sa.Column("free_on_hand", sa.Integer, sa.Computed("on_hand - hard_reserved", persisted=False)),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("updated_at", dt(), nullable=False, server_default=NOW_ON_UPDATE),
        sa.CheckConstraint("on_hand >= 0", name="ck_invbal_on_hand"),
        sa.CheckConstraint("hard_reserved >= 0 AND hard_reserved <= on_hand", name="ck_invbal_reserved"),
        **TABLE_OPTS,
    )

    # Append-only record of every change to on_hand. UNIQUE(source_type, source_id)
    # stops a receipt or shipment from being counted twice, even if app logic
    # fails (RULES 5.2, EC-R01/R02, EC-O14). Adjustments have source_id NULL;
    # MySQL allows any number of NULLs in a unique index.
    op.create_table(
        "inventory_ledger",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("sku_id", sa.BigInteger, sa.ForeignKey("skus.id", name="fk_ledger_sku"), nullable=False),
        sa.Column("location_id", sa.BigInteger, sa.ForeignKey("locations.id", name="fk_ledger_location"),
                  nullable=False),
        sa.Column("delta", sa.Integer, nullable=False),
        sa.Column("on_hand_after", sa.Integer, nullable=False),
        sa.Column("source_type", sa.Enum("RECEIPT", "SHIPMENT", "ADJUSTMENT"), nullable=False),
        sa.Column("source_id", sa.BigInteger, nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("actor_id", sa.BigInteger, sa.ForeignKey("users.id", name="fk_ledger_actor"), nullable=True),
        sa.Column("request_id", sa.CHAR(36), nullable=True),
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.UniqueConstraint("source_type", "source_id", name="uq_ledger_source"),
        sa.CheckConstraint("delta <> 0", name="ck_ledger_delta"),
        sa.CheckConstraint("on_hand_after >= 0", name="ck_ledger_on_hand_after"),
        sa.CheckConstraint(
            "(source_type = 'ADJUSTMENT' AND source_id IS NULL AND reason IS NOT NULL AND reason <> '')"
            " OR (source_type <> 'ADJUSTMENT' AND source_id IS NOT NULL)",
            name="ck_ledger_source_shape",
        ),
        **TABLE_OPTS,
    )
    op.create_index("ix_ledger_sku_loc_time", "inventory_ledger", ["sku_id", "location_id", "created_at"])

    # Inbound supply (RULES 5). Receipts are never deleted, only canceled.
    op.create_table(
        "receipts",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("receipt_number", sa.String(64), nullable=False),
        sa.Column("sku_id", sa.BigInteger, sa.ForeignKey("skus.id", name="fk_receipts_sku"), nullable=False),
        sa.Column("location_id", sa.BigInteger, sa.ForeignKey("locations.id", name="fk_receipts_location"),
                  nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False),
        sa.Column("status", sa.Enum(*RECEIPT_STATUS), nullable=False, server_default="PLANNED"),
        sa.Column("expected_arrival_time", dt(), nullable=False, comment="UTC"),
        sa.Column("original_expected_arrival", dt(), nullable=False,
                  comment="Set at creation, never updated; baseline for 'delayed'"),
        sa.Column("received_qty", sa.Integer, nullable=True),
        sa.Column("received_at", dt(), nullable=True),
        sa.Column("canceled_at", dt(), nullable=True),
        sa.Column("cancel_reason", sa.String(500), nullable=True),
        sa.Column("source_updated_at", dt(), nullable=True,
                  comment="Last applied external timestamp; older updates are ignored (EC-R16)"),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_by", sa.BigInteger, sa.ForeignKey("users.id", name="fk_receipts_created_by"),
                  nullable=True),
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.Column("updated_at", dt(), nullable=False, server_default=NOW_ON_UPDATE),
        sa.UniqueConstraint("receipt_number", name="uq_receipts_number"),
        sa.CheckConstraint("quantity > 0", name="ck_receipts_quantity"),
        sa.CheckConstraint(
            "(status = 'RECEIVED') = (received_qty IS NOT NULL AND received_at IS NOT NULL)",
            name="ck_receipts_received_shape",
        ),
        sa.CheckConstraint("received_qty IS NULL OR received_qty > 0", name="ck_receipts_received_qty"),
        sa.CheckConstraint("(status = 'CANCELED') = (canceled_at IS NOT NULL)", name="ck_receipts_canceled_shape"),
        **TABLE_OPTS,
    )
    # The engine reads open receipts for one SKU, ordered by arrival.
    op.create_index("ix_receipts_sku_status_eta", "receipts", ["sku_id", "status", "expected_arrival_time"])
    # Finds overdue receipts across all SKUs.
    op.create_index("ix_receipts_status_eta", "receipts", ["status", "expected_arrival_time"])

    # Every change to a receipt (RULES 5.3). Gives the order timeline its
    # "R-104 slipped from Oct 12 to Oct 17" events.
    op.create_table(
        "receipt_history",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("receipt_id", sa.BigInteger, sa.ForeignKey("receipts.id", name="fk_rcpthist_receipt"),
                  nullable=False),
        sa.Column("change_type",
                  sa.Enum("CREATED", "EDITED", "EXPEDITED", "STATUS_CHANGED", "EXTERNAL_UPDATE"),
                  nullable=False),
        sa.Column("old_expected_arrival", dt(), nullable=True),
        sa.Column("new_expected_arrival", dt(), nullable=True),
        sa.Column("old_quantity", sa.Integer, nullable=True),
        sa.Column("new_quantity", sa.Integer, nullable=True),
        sa.Column("old_status", sa.Enum(*RECEIPT_STATUS), nullable=True),
        sa.Column("new_status", sa.Enum(*RECEIPT_STATUS), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("actor_id", sa.BigInteger, sa.ForeignKey("users.id", name="fk_rcpthist_actor"), nullable=True),
        sa.Column("source_updated_at", dt(), nullable=True),
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.CheckConstraint("change_type <> 'EXPEDITED' OR (reason IS NOT NULL AND reason <> '')",
                           name="ck_rcpthist_expedite_reason"),
        **TABLE_OPTS,
    )
    op.create_index("ix_rcpthist_receipt_time", "receipt_history", ["receipt_id", "created_at"])


def downgrade() -> None:
    op.drop_table("receipt_history")
    op.drop_table("receipts")
    op.drop_table("inventory_ledger")
    op.drop_table("inventory_balances")
