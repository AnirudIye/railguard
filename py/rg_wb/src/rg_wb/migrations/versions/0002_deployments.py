"""deployments, the lifecycle event outbox and shadow comparisons

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"


def _id() -> sa.Column[int]:
    return sa.Column("id", sa.Integer, primary_key=True)


def _ts(name: str, *, now: bool = True) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=not now,
        server_default=sa.func.now() if now else None,
    )


def upgrade() -> None:
    op.create_table(
        "deployments",
        _id(),
        sa.Column("version_id", sa.Integer, sa.ForeignKey("model_versions.id"), nullable=False),
        sa.Column(
            "mode",
            sa.Enum("CHAMPION", "SHADOW", name="deploymentmode", native_enum=False, length=16),
            nullable=False,
        ),
        _ts("started_at"),
        _ts("ended_at", now=False),
        sa.Column("promoted_by", sa.String, nullable=False),
    )
    op.create_table(
        "lifecycle_events",
        _id(),
        sa.Column("event", JSONB, nullable=False),
        _ts("created_at"),
        _ts("published_at", now=False),
    )
    op.create_table(
        "shadow_comparisons",
        _id(),
        sa.Column("version_id", sa.Integer, sa.ForeignKey("model_versions.id"), nullable=False),
        # NULL: compared with the scorer's rules-only decisions (the model has no champion)
        sa.Column("champion_version_id", sa.Integer, sa.ForeignKey("model_versions.id")),
        sa.Column("sim_days", sa.Integer, nullable=False),
        sa.Column("metrics", JSONB, nullable=False),
        sa.Column("report_uri", sa.String, nullable=False),
        sa.Column("report_sha256", sa.String, nullable=False),
        sa.Column("created_by", sa.String, nullable=False),
        _ts("created_at"),
    )


def downgrade() -> None:
    for t in ("shadow_comparisons", "lifecycle_events", "deployments"):
        op.drop_table(t)
