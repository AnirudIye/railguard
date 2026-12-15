"""monitoring logs, runs, the retrain queue and finding de-duplication keys

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"


def _ts(name: str, *, now: bool = True) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=not now,
        server_default=sa.func.now() if now else None,
    )


def upgrade() -> None:
    # Partitions are created on demand by rg_common.inventory.ensure_partition.
    op.execute(
        """
        CREATE TABLE decision_log (
            sim_day int NOT NULL,
            uetr text NOT NULL,
            event_time timestamptz NOT NULL,
            decision text NOT NULL,
            score float8,
            model_name text,
            model_version int,
            mode text NOT NULL,
            rules_fired text[] NOT NULL,
            features float8[] NOT NULL,
            amount_cents bigint NOT NULL,
            kafka_partition int NOT NULL,
            kafka_offset bigint NOT NULL,
            PRIMARY KEY (sim_day, uetr, kafka_offset)
        ) PARTITION BY RANGE (sim_day)
        """
    )
    op.create_table(
        "shadow_log",
        sa.Column("sim_day", sa.Integer, nullable=False),
        sa.Column("uetr", sa.Text, nullable=False),
        _ts("event_time"),
        sa.Column("model_name", sa.Text, nullable=False),
        sa.Column("model_version", sa.Integer, nullable=False),
        sa.Column("score", sa.Float, nullable=False),
        sa.Column("would_decide", sa.Text, nullable=False),
        sa.Column("champion_version", sa.Integer),
        sa.Column("champion_decision", sa.Text, nullable=False),
        sa.Column("kafka_partition", sa.Integer, nullable=False),
        sa.Column("kafka_offset", sa.BigInteger, nullable=False),
        sa.PrimaryKeyConstraint("uetr", "model_version", "kafka_offset"),
    )
    op.create_index("ix_shadow_log_version_day", "shadow_log", ["model_version", "sim_day"])
    op.create_table(
        "label_log",
        sa.Column("uetr", sa.Text, primary_key=True),
        sa.Column("is_fraud", sa.Boolean, nullable=False),
        sa.Column("fraud_type", sa.Text),
        _ts("labelled_at"),
        sa.Column("label_sim_day", sa.Integer, nullable=False),
        sa.Column("source", sa.Text, nullable=False),
    )
    op.create_table(
        "dlq_log",
        sa.Column("sim_day", sa.Integer, nullable=False),
        sa.Column("error_code", sa.Text, nullable=False),
        sa.Column("kafka_partition", sa.Integer, nullable=False),
        sa.Column("kafka_offset", sa.BigInteger, nullable=False),
        sa.PrimaryKeyConstraint("kafka_partition", "kafka_offset"),
    )
    op.create_table(
        "monitoring_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("version_id", sa.Integer, sa.ForeignKey("model_versions.id"), nullable=False),
        sa.Column("sim_day", sa.Integer, nullable=False),
        # same text-not-PG-enum storage as deployments.mode
        sa.Column(
            "mode",
            sa.Enum("CHAMPION", "SHADOW", name="deploymentmode", native_enum=False, length=16),
            nullable=False,
        ),
        sa.Column("metrics", JSONB, nullable=False),
        sa.Column("breaches", JSONB, nullable=False),
        _ts("created_at"),
        sa.UniqueConstraint("version_id", "sim_day", "mode", name="uq_monitoring_runs_key"),
    )
    op.create_table(
        "retrain_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("model_id", sa.Integer, sa.ForeignKey("models.id"), nullable=False),
        sa.Column("reason_finding_id", sa.Integer, sa.ForeignKey("findings.id")),
        _ts("requested_at"),
        sa.Column(
            "status",
            sa.Enum(
                "QUEUED",
                "WAITING_FOR_LABELS",
                "RUNNING",
                "DONE",
                "FAILED",
                name="retrainstatus",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("locked_by", sa.String),
        _ts("locked_at", now=False),
        sa.Column("result_version_id", sa.Integer, sa.ForeignKey("model_versions.id")),
        sa.Column("requested_sim_day", sa.Integer, nullable=False),
        sa.Column("breach_sim_day", sa.Integer, nullable=False),
        sa.Column("released_sim_day", sa.Integer),
        sa.Column("release_reason", sa.Text),
        sa.Column("last_error", sa.Text),
        _ts("next_attempt_at", now=False),
    )
    # R7: one active request per model
    op.execute(
        "CREATE UNIQUE INDEX uq_retrain_one_active ON retrain_requests (model_id) "
        "WHERE status IN ('QUEUED', 'WAITING_FOR_LABELS', 'RUNNING')"
    )
    op.add_column("findings", sa.Column("metric", sa.Text))
    op.add_column("findings", sa.Column("feature", sa.Text))
    op.add_column(
        "findings",
        sa.Column("evidence", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.add_column("findings", sa.Column("first_sim_day", sa.Integer))
    op.add_column("findings", sa.Column("last_sim_day", sa.Integer))
    op.add_column(
        "findings",
        sa.Column("closed_by_deployment_id", sa.Integer, sa.ForeignKey("deployments.id")),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_findings_open_monitoring ON findings "
        "(model_id, version_id, metric, coalesce(feature, '')) "
        "WHERE source = 'MONITORING' AND status = 'OPEN'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX uq_findings_open_monitoring")
    for c in (
        "closed_by_deployment_id",
        "last_sim_day",
        "first_sim_day",
        "evidence",
        "feature",
        "metric",
    ):
        op.drop_column("findings", c)
    for t in ("retrain_requests", "monitoring_runs", "dlq_log", "label_log", "shadow_log"):
        op.drop_table(t)
    op.execute("DROP TABLE decision_log")  # takes its partitions with it
