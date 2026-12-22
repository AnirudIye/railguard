"""one open deployment of each mode per model, risk tiers 1 to 3, and lifecycle events with a key

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.add_column("deployments", sa.Column("model_id", sa.Integer, sa.ForeignKey("models.id")))
    op.execute(
        "UPDATE deployments d SET model_id = v.model_id "
        "FROM model_versions v WHERE v.id = d.version_id"
    )
    op.alter_column("deployments", "model_id", nullable=False)
    op.create_index(
        "uq_deployments_one_open",
        "deployments",
        ["model_id", "mode"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_check_constraint("ck_models_risk_tier", "models", "risk_tier BETWEEN 1 AND 3")
    op.create_check_constraint(
        "ck_lifecycle_events_model_name", "lifecycle_events", "event ->> 'model_name' IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_constraint("ck_lifecycle_events_model_name", "lifecycle_events")
    op.drop_constraint("ck_models_risk_tier", "models")
    op.drop_index("uq_deployments_one_open", "deployments")
    op.drop_column("deployments", "model_id")
