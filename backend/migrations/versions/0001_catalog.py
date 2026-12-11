"""Catalog and network: users, locations, customers, skus.

Revision ID: 0001_catalog
Revises:
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0001_catalog"
down_revision = None
branch_labels = None
depends_on = None

TABLE_OPTS = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci")
NOW = sa.text("CURRENT_TIMESTAMP(6)")
NOW_ON_UPDATE = sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)")


def dt() -> mysql.DATETIME:
    return mysql.DATETIME(fsp=6)


def pk() -> sa.Column:
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True)


def version() -> sa.Column:
    return sa.Column("version", sa.Integer, nullable=False, server_default="1")


def timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", dt(), nullable=False, server_default=NOW),
        sa.Column("updated_at", dt(), nullable=False, server_default=NOW_ON_UPDATE),
    ]


def upgrade() -> None:
    # Stub auth: a bearer token maps to a user, so every audit row has an actor.
    op.create_table(
        "users",
        pk(),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(128), nullable=False),
        sa.Column("role", sa.Enum("PLANNER", "SUPPORT", "ADMIN"), nullable=False, server_default="PLANNER"),
        sa.Column("api_token_hash", sa.CHAR(64), nullable=False, comment="sha256 hex of the bearer token"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        *timestamps(),
        sa.UniqueConstraint("username", name="uq_users_username"),
        sa.UniqueConstraint("api_token_hash", name="uq_users_token"),
        **TABLE_OPTS,
    )

    op.create_table(
        "locations",
        pk(),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=True, comment="IANA name; NULL means DEFAULT_TZ (RULES 2.4)"),
        sa.Column("handling_days", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        version(),
        *timestamps(),
        sa.UniqueConstraint("code", name="uq_locations_code"),
        sa.CheckConstraint("handling_days >= 0", name="ck_locations_handling_days"),
        **TABLE_OPTS,
    )

    # Customer-level preferred location: the lowest-precedence preference (RULES 4.5).
    op.create_table(
        "customers",
        pk(),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "preferred_location_id",
            sa.BigInteger,
            sa.ForeignKey("locations.id", name="fk_customers_pref_location"),
            nullable=True,
        ),
        version(),
        *timestamps(),
        sa.UniqueConstraint("name", name="uq_customers_name"),
        **TABLE_OPTS,
    )

    # The skus row doubles as the per-SKU recompute lock (SELECT ... FOR UPDATE, RULES 4.8).
    op.create_table(
        "skus",
        pk(),
        sa.Column("sku_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("uom", sa.String(16), nullable=True),
        sa.Column("lead_time_days", sa.SmallInteger, nullable=True,
                  comment="Used to estimate promises for short qty; NULL means UNPROMISABLE"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("plan_version", sa.BigInteger, nullable=False, server_default="0",
                  comment="Bumped only when a recompute changes the plan"),
        sa.Column("planned_at", dt(), nullable=True),
        version(),
        *timestamps(),
        sa.UniqueConstraint("sku_code", name="uq_skus_code"),
        sa.CheckConstraint("lead_time_days IS NULL OR lead_time_days >= 0", name="ck_skus_lead_time"),
        **TABLE_OPTS,
    )


def downgrade() -> None:
    op.drop_table("skus")
    op.drop_table("customers")
    op.drop_table("locations")
    op.drop_table("users")
