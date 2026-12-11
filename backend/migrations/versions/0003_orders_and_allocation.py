"""Demand and plan: orders, order lines, shipments, allocations.

Revision ID: 0003_orders_and_allocation
Revises: 0002_supply
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0003_orders_and_allocation"
down_revision = "0002_supply"
branch_labels = None
depends_on = None

TABLE_OPTS = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci")
NOW = sa.text("CURRENT_TIMESTAMP(6)")
NOW_ON_UPDATE = sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)")


def dt() -> mysql.DATETIME:
    return mysql.DATETIME(fsp=6)


def upgrade() -> None:
    op.create_table(
        "orders",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("order_number", sa.String(64), nullable=False),
        sa.Column("customer_id", sa.BigInteger, sa.ForeignKey("customers.id", name="fk_orders_customer"),
                  nullable=True),
        sa.Column("customer_name", sa.String(255), nullable=False),
        # MySQL sorts ENUMs by declaration index, so ORDER BY priority DESC gives HIGH first.
        sa.Column("priority", sa.Enum("LOW", "MED", "HIGH"), nullable=False, server_default="MED"),
        sa.Column("status", sa.Enum("DRAFT", "CONFIRMED", "FULFILLING", "SHIPPED", "CANCELED"),
                  nullable=False, server_default="DRAFT"),
        sa.Column("requested_ship_date", sa.Date, nullable=True),
        sa.Column("preferred_location_id", sa.BigInteger,
                  sa.ForeignKey("locations.id", name="fk_orders_pref_location"), nullable=True),
        sa.Column("confirmed_at", dt(), nullable=True, comment="Rank key #2 (RULES 4.3); set once"),
        sa.Column("closed_at", dt(), nullable=True, comment="When the order became SHIPPED or CANCELED"),
        sa.Column("cancel_reason", sa.String(500), nullable=True),
        # Denormalized from lines and exceptions by each recompute; used only for list sorting and filtering.
        sa.Column("promised_date", sa.Date, nullable=True, comment="Latest effective promise across open lines"),
        sa.Column("risk_score", sa.Integer, nullable=False, server_default="0"),
        sa.Column("open_exception_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_by", sa.BigInteger, sa.ForeignKey("users.id", name="fk_orders_created_by"),
                  nullable=True),
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.Column("updated_at", dt(), nullable=False, server_default=NOW_ON_UPDATE),
        sa.UniqueConstraint("order_number", name="uq_orders_number"),
        sa.CheckConstraint("status NOT IN ('CONFIRMED', 'FULFILLING') OR confirmed_at IS NOT NULL",
                           name="ck_orders_confirmed_at"),
        sa.CheckConstraint("(status IN ('SHIPPED', 'CANCELED')) = (closed_at IS NOT NULL)",
                           name="ck_orders_closed_at"),
        **TABLE_OPTS,
    )
    op.create_index("ix_orders_status_rank", "orders", ["status", "priority", "confirmed_at"])
    op.create_index("ix_orders_customer_name", "orders", ["customer_name"])
    op.create_index("ix_orders_promised_date", "orders", ["promised_date"])
    op.create_index("ix_orders_risk", "orders", ["risk_score"])
    op.create_index("ix_orders_requested", "orders", ["requested_ship_date"])
    op.create_index("ix_orders_created", "orders", ["created_at"])

    op.create_table(
        "order_lines",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        # CASCADE only takes effect when a DRAFT order is deleted. Confirmed orders are never deleted.
        sa.Column("order_id", sa.BigInteger,
                  sa.ForeignKey("orders.id", name="fk_lines_order", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.SmallInteger, nullable=False),
        sa.Column("sku_id", sa.BigInteger, sa.ForeignKey("skus.id", name="fk_lines_sku"), nullable=False),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("preferred_location_id", sa.BigInteger,
                  sa.ForeignKey("locations.id", name="fk_lines_pref_location"), nullable=True),
        # Fulfillment counters (RULES 7.2). released_qty is released but not yet shipped.
        sa.Column("released_qty", sa.Integer, nullable=False, server_default="0"),
        sa.Column("shipped_qty", sa.Integer, nullable=False, server_default="0"),
        sa.Column("canceled_qty", sa.Integer, nullable=False, server_default="0"),
        sa.Column("open_qty", sa.Integer,
                  sa.Computed("qty - released_qty - shipped_qty - canceled_qty", persisted=True)),
        # Engine output (RULES 3, 4.6). Overwritten by each recompute.
        sa.Column("planned_location_id", sa.BigInteger,
                  sa.ForeignKey("locations.id", name="fk_lines_planned_location"), nullable=True),
        sa.Column("allocated_qty", sa.Integer, nullable=False, server_default="0"),
        sa.Column("pegged_qty", sa.Integer, nullable=False, server_default="0"),
        sa.Column("short_qty", sa.Integer, nullable=False, server_default="0"),
        sa.Column("backordered_qty", sa.Integer, sa.Computed("pegged_qty + short_qty", persisted=True)),
        sa.Column("promised_date", sa.Date, nullable=True),
        sa.Column("promise_basis", sa.Enum("ON_HAND", "INBOUND", "ESTIMATED_LEAD_TIME", "UNPROMISABLE"),
                  nullable=True),
        sa.Column("promise_reason", sa.String(500), nullable=True),
        sa.Column("plan_version", sa.BigInteger, nullable=True, comment="skus.plan_version of the last change"),
        sa.Column("planned_at", dt(), nullable=True),
        # Planner override (RULES 8.3). The computed promise is kept alongside it.
        sa.Column("override_date", sa.Date, nullable=True),
        sa.Column("override_reason", sa.String(500), nullable=True),
        sa.Column("override_by", sa.BigInteger, sa.ForeignKey("users.id", name="fk_lines_override_by"),
                  nullable=True),
        sa.Column("override_at", dt(), nullable=True),
        sa.Column("effective_promised_date", sa.Date,
                  sa.Computed("COALESCE(override_date, promised_date)", persisted=True)),
        # Soft delete after confirmation keeps exception, allocation and audit history intact.
        sa.Column("deleted_at", dt(), nullable=True),
        sa.Column("active_sku_id", sa.BigInteger,
                  sa.Computed("IF(deleted_at IS NULL, sku_id, NULL)", persisted=True)),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.Column("updated_at", dt(), nullable=False, server_default=NOW_ON_UPDATE),
        sa.UniqueConstraint("order_id", "line_no", name="uq_lines_order_line_no"),
        # One active line per SKU per order (EC-O10). Soft-deleted lines give NULL, which never collides.
        sa.UniqueConstraint("order_id", "active_sku_id", name="uq_lines_order_active_sku"),
        sa.CheckConstraint("qty > 0", name="ck_lines_qty"),
        sa.CheckConstraint("released_qty >= 0 AND shipped_qty >= 0 AND canceled_qty >= 0",
                           name="ck_lines_counters_nonneg"),
        sa.CheckConstraint("released_qty + shipped_qty + canceled_qty <= qty", name="ck_lines_counters_le_qty"),
        sa.CheckConstraint("allocated_qty >= 0 AND pegged_qty >= 0 AND short_qty >= 0",
                           name="ck_lines_plan_nonneg"),
        sa.CheckConstraint(
            "override_date IS NULL OR (override_reason IS NOT NULL AND override_reason <> '')",
            name="ck_lines_override_reason",
        ),
        **TABLE_OPTS,
    )
    # Engine snapshot: open demand for one SKU.
    op.create_index("ix_lines_sku_open", "order_lines", ["sku_id", "open_qty"])
    op.create_index("ix_lines_planned_location", "order_lines", ["planned_location_id"])

    # A release or split shipment (RULES 7.2, 8.4). RELEASED rows make up inventory_balances.hard_reserved.
    op.create_table(
        "shipments",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.BigInteger, sa.ForeignKey("orders.id", name="fk_ship_order"), nullable=False),
        sa.Column("order_line_id", sa.BigInteger, sa.ForeignKey("order_lines.id", name="fk_ship_line"),
                  nullable=False),
        sa.Column("sku_id", sa.BigInteger, sa.ForeignKey("skus.id", name="fk_ship_sku"), nullable=False),
        sa.Column("location_id", sa.BigInteger, sa.ForeignKey("locations.id", name="fk_ship_location"),
                  nullable=False),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("status", sa.Enum("RELEASED", "SHIPPED", "CANCELED"), nullable=False, server_default="RELEASED"),
        sa.Column("released_at", dt(), nullable=False, server_default=NOW),
        sa.Column("shipped_at", dt(), nullable=True),
        sa.Column("canceled_at", dt(), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_by", sa.BigInteger, sa.ForeignKey("users.id", name="fk_ship_created_by"),
                  nullable=True),
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.Column("updated_at", dt(), nullable=False, server_default=NOW_ON_UPDATE),
        sa.CheckConstraint("qty > 0", name="ck_ship_qty"),
        sa.CheckConstraint("(status = 'SHIPPED') = (shipped_at IS NOT NULL)", name="ck_ship_shipped_at"),
        sa.CheckConstraint("(status = 'CANCELED') = (canceled_at IS NOT NULL)", name="ck_ship_canceled_at"),
        **TABLE_OPTS,
    )
    op.create_index("ix_ship_sku_loc_status", "shipments", ["sku_id", "location_id", "status"])
    op.create_index("ix_ship_line", "shipments", ["order_line_id"])

    # Pegs: materialized engine output (RULES 4.5, 4.8). Each recompute replaces
    # the set for its SKU by diffing. Rows are never adjusted with += / -=.
    op.create_table(
        "allocations",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("order_line_id", sa.BigInteger,
                  sa.ForeignKey("order_lines.id", name="fk_alloc_line", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.BigInteger,
                  sa.ForeignKey("orders.id", name="fk_alloc_order", ondelete="CASCADE"), nullable=False),
        sa.Column("sku_id", sa.BigInteger, sa.ForeignKey("skus.id", name="fk_alloc_sku"), nullable=False),
        sa.Column("location_id", sa.BigInteger, sa.ForeignKey("locations.id", name="fk_alloc_location"),
                  nullable=False),
        sa.Column("source_type", sa.Enum("ON_HAND", "RECEIPT"), nullable=False),
        sa.Column("receipt_id", sa.BigInteger, sa.ForeignKey("receipts.id", name="fk_alloc_receipt"),
                  nullable=True),
        # 0 = on-hand. A unique key needs a non-NULL column here.
        sa.Column("source_key", sa.BigInteger, sa.Computed("IFNULL(receipt_id, 0)", persisted=True)),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("available_date", sa.Date, nullable=False, comment="Local date at location_id"),
        sa.Column("plan_version", sa.BigInteger, nullable=False),
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.Column("updated_at", dt(), nullable=False, server_default=NOW_ON_UPDATE),
        sa.UniqueConstraint("order_line_id", "source_key", name="uq_alloc_line_source"),
        sa.CheckConstraint("qty > 0", name="ck_alloc_qty"),
        sa.CheckConstraint("(source_type = 'ON_HAND') = (receipt_id IS NULL)", name="ck_alloc_source_shape"),
        **TABLE_OPTS,
    )
    # ATP and timeline: pegs per SKU and location over time.
    op.create_index("ix_alloc_sku_loc_date", "allocations", ["sku_id", "location_id", "available_date"])
    # Finds every line that depends on a receipt (delays, cancels: EC-R09, EC-R14).
    op.create_index("ix_alloc_receipt", "allocations", ["receipt_id"])


def downgrade() -> None:
    op.drop_table("allocations")
    op.drop_table("shipments")
    op.drop_table("order_lines")
    op.drop_table("orders")
