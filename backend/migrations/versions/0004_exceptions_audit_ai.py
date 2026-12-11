"""Operations: exceptions, audit log, idempotency keys, AI interactions.

Revision ID: 0004_exceptions_audit_ai
Revises: 0003_orders_and_allocation
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0004_exceptions_audit_ai"
down_revision = "0003_orders_and_allocation"
branch_labels = None
depends_on = None

TABLE_OPTS = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci")
NOW = sa.text("CURRENT_TIMESTAMP(6)")
NOW_ON_UPDATE = sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)")

EXCEPTION_TYPES = (
    "UNPROMISABLE",
    "INBOUND_CANCELED",
    "HIGH_PRI_NOT_ON_HAND",
    "LATE_VS_REQUESTED",
    "INBOUND_DELAYED",
    "RECEIPT_OVERDUE",
    "PROMISE_SLIPPED",
    "BACKORDERED",
    "OVERRIDE_UNSUPPORTED",
)


def dt() -> mysql.DATETIME:
    return mysql.DATETIME(fsp=6)


def upgrade() -> None:
    # Derived by each recompute (RULES 9). open_key allows at most one unresolved
    # row per (line, type). Resolved rows get NULL and are kept as history (EC-X02, EC-X03).
    op.create_table(
        "exceptions",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.BigInteger, sa.ForeignKey("orders.id", name="fk_exc_order"), nullable=False),
        sa.Column("order_line_id", sa.BigInteger, sa.ForeignKey("order_lines.id", name="fk_exc_line"),
                  nullable=False),
        sa.Column("sku_id", sa.BigInteger, sa.ForeignKey("skus.id", name="fk_exc_sku"), nullable=False),
        sa.Column("type", sa.Enum(*EXCEPTION_TYPES), nullable=False),
        sa.Column("severity", sa.SmallInteger, nullable=False),
        sa.Column("status", sa.Enum("OPEN", "ACKNOWLEDGED", "RESOLVED"), nullable=False, server_default="OPEN"),
        sa.Column("receipt_id", sa.BigInteger, sa.ForeignKey("receipts.id", name="fk_exc_receipt"),
                  nullable=True, comment="The receipt this exception depends on, if any"),
        sa.Column("details", sa.JSON, nullable=True,
                  comment="Old and new promise, days late, alternative locations, ..."),
        sa.Column("first_detected_at", dt(), nullable=False, server_default=NOW),
        sa.Column("last_evaluated_at", dt(), nullable=False, server_default=NOW),
        sa.Column("acknowledged_by", sa.BigInteger, sa.ForeignKey("users.id", name="fk_exc_ack_by"),
                  nullable=True),
        sa.Column("acknowledged_at", dt(), nullable=True),
        sa.Column("ack_note", sa.String(500), nullable=True),
        sa.Column("resolved_at", dt(), nullable=True),
        sa.Column("resolved_by", sa.Enum("SYSTEM", "USER"), nullable=True),
        sa.Column("resolution",
                  sa.Enum("CONDITION_CLEARED", "ORDER_CLOSED", "LINE_CLOSED", "SUPERSEDED", "MANUAL"),
                  nullable=True),
        sa.Column("open_key", sa.String(64),
                  sa.Computed("IF(status <> 'RESOLVED', CONCAT(order_line_id, ':', type), NULL)", persisted=True)),
        sa.UniqueConstraint("open_key", name="uq_exc_open_key"),
        sa.CheckConstraint("severity BETWEEN 1 AND 5", name="ck_exc_severity"),
        sa.CheckConstraint(
            "(status = 'RESOLVED') = (resolved_at IS NOT NULL AND resolution IS NOT NULL)",
            name="ck_exc_resolved_shape",
        ),
        **TABLE_OPTS,
    )
    op.create_index("ix_exc_status_type", "exceptions", ["status", "type"])
    op.create_index("ix_exc_order_status", "exceptions", ["order_id", "status"])
    op.create_index("ix_exc_receipt", "exceptions", ["receipt_id"])

    # Append-only. No foreign keys, so rows outlive deleted DRAFT orders and
    # always load quickly. Holds planner actions, state changes, engine plan diffs and AI applies.
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("occurred_at", dt(), nullable=False, server_default=NOW),
        sa.Column("actor_type", sa.Enum("USER", "SYSTEM"), nullable=False),
        sa.Column("actor_id", sa.BigInteger, nullable=True),
        sa.Column("action", sa.String(64), nullable=False, comment="e.g. ORDER_CONFIRMED, RECEIPT_EXPEDITED, PLAN_CHANGED"),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.BigInteger, nullable=False),
        sa.Column("order_id", sa.BigInteger, nullable=True),
        sa.Column("sku_id", sa.BigInteger, nullable=True),
        sa.Column("location_id", sa.BigInteger, nullable=True),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("before_json", sa.JSON, nullable=True),
        sa.Column("after_json", sa.JSON, nullable=True),
        sa.Column("request_id", sa.CHAR(36), nullable=True, comment="Groups all rows written by one API call"),
        sa.Column("ai_interaction_id", sa.BigInteger, nullable=True),
        **TABLE_OPTS,
    )
    op.create_index("ix_audit_entity", "audit_log", ["entity_type", "entity_id", "occurred_at"])
    op.create_index("ix_audit_order", "audit_log", ["order_id", "occurred_at"])
    op.create_index("ix_audit_sku", "audit_log", ["sku_id", "location_id", "occurred_at"])
    op.create_index("ix_audit_request", "audit_log", ["request_id"])

    # Retried or duplicate POSTs (RULES 10). The key row is claimed in its own
    # short transaction before the work runs. A second request with the same key
    # gets 409 while the first is IN_PROGRESS, the stored response once COMPLETED,
    # and 422 if its body hash differs.
    op.create_table(
        "idempotency_keys",
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", name="fk_idem_user"), primary_key=True),
        sa.Column("idem_key", sa.String(128), primary_key=True),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("path", sa.String(255), nullable=False),
        sa.Column("request_hash", sa.CHAR(64), nullable=False),
        sa.Column("state", sa.Enum("IN_PROGRESS", "COMPLETED"), nullable=False, server_default="IN_PROGRESS"),
        sa.Column("response_status", sa.SmallInteger, nullable=True),
        sa.Column("response_body", sa.JSON, nullable=True),
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.Column("expires_at", dt(), nullable=False),
        **TABLE_OPTS,
    )
    op.create_index("ix_idem_expires", "idempotency_keys", ["expires_at"])

    # Every AI call: what was sent, what came back, what the user decided, what was applied (RULES 11).
    op.create_table(
        "ai_interactions",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("feature",
                  sa.Enum("NOTE_TO_ACTIONS", "EXCEPTION_SUMMARY", "CUSTOMER_MESSAGE", "SHORTAGE_INSIGHTS"),
                  nullable=False),
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", name="fk_ai_user"), nullable=False),
        sa.Column("order_id", sa.BigInteger, nullable=True, comment="No FK: the log outlives deleted drafts"),
        sa.Column("input_text", mysql.MEDIUMTEXT, nullable=True),
        sa.Column("context_json", sa.JSON, nullable=True, comment="Grounding data sent to the model"),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("prompt_text", mysql.MEDIUMTEXT, nullable=False),
        sa.Column("response_text", mysql.MEDIUMTEXT, nullable=True),
        sa.Column("proposal_json", sa.JSON, nullable=True, comment="Validated, structured proposal"),
        sa.Column("entity_versions", sa.JSON, nullable=True,
                  comment="Version of each referenced entity; a mismatch on apply gives 409 proposal_stale"),
        sa.Column("status", sa.Enum("GENERATED", "FAILED", "REJECTED", "APPLIED"), nullable=False),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("input_tokens", sa.Integer, nullable=True),
        sa.Column("output_tokens", sa.Integer, nullable=True),
        sa.Column("latency_ms", sa.Integer, nullable=True),
        sa.Column("decided_by", sa.BigInteger, sa.ForeignKey("users.id", name="fk_ai_decided_by"), nullable=True),
        sa.Column("decided_at", dt(), nullable=True),
        sa.Column("apply_result", sa.JSON, nullable=True),
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.Column("updated_at", dt(), nullable=False, server_default=NOW_ON_UPDATE),
        sa.CheckConstraint(
            "status NOT IN ('REJECTED', 'APPLIED') OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="ck_ai_decision_shape",
        ),
        **TABLE_OPTS,
    )
    op.create_index("ix_ai_feature_time", "ai_interactions", ["feature", "created_at"])
    op.create_index("ix_ai_order", "ai_interactions", ["order_id"])


def downgrade() -> None:
    op.drop_table("ai_interactions")
    op.drop_table("idempotency_keys")
    op.drop_table("audit_log")
    op.drop_table("exceptions")
