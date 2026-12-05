"""inventory schema and the append-only audit log

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None


def _enum(*values: str, name: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, length=16)


def _id() -> sa.Column[int]:
    return sa.Column("id", sa.Integer, primary_key=True)


def _ts(name: str, *, now: bool = True) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=not now,
        server_default=sa.func.now() if now else None,
    )


LEVEL = ("HIGH", "MEDIUM", "LOW")


def upgrade() -> None:
    op.create_table(
        "models",
        _id(),
        sa.Column("name", sa.String, nullable=False, unique=True),
        sa.Column("purpose", sa.Text, nullable=False),
        sa.Column("owner", sa.String, nullable=False),
        sa.Column("materiality", _enum(*LEVEL, name="level"), nullable=False),
        sa.Column("complexity", _enum(*LEVEL, name="level"), nullable=False),
        sa.Column("risk_tier", sa.Integer, nullable=False),
        _ts("created_at"),
    )
    op.create_table(
        "model_versions",
        _id(),
        sa.Column("model_id", sa.Integer, sa.ForeignKey("models.id"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column(
            "status",
            _enum(
                "SUBMITTED",
                "IN_VALIDATION",
                "VALIDATED_PASS",
                "VALIDATED_FAIL",
                "APPROVED",
                "REJECTED",
                "DEPLOYED",
                "RETIRED",
                name="status",
            ),
            nullable=False,
        ),
        sa.Column("artifact_uri", sa.String, nullable=False),
        sa.Column("artifact_sha256", sa.String, nullable=False),
        sa.Column("meta", JSONB, nullable=False),
        sa.Column("feature_spec_version", sa.String, nullable=False),
        sa.Column("developer", sa.String, nullable=False),
        sa.Column("git_commit", sa.String, nullable=False),
        sa.Column("dataset_sha256", sa.String, nullable=False),
        _ts("created_at"),
        sa.UniqueConstraint("model_id", "version"),
    )
    op.create_table(
        "validation_runs",
        _id(),
        sa.Column("version_id", sa.Integer, sa.ForeignKey("model_versions.id"), nullable=False),
        sa.Column("validator", sa.String, nullable=False),
        sa.Column("suite_version", sa.String, nullable=False),
        _ts("started_at"),
        _ts("finished_at", now=False),
        sa.Column("result", _enum("PASS", "FAIL", name="runresult")),
        sa.Column("report_uri", sa.String),
        sa.Column("report_sha256", sa.String),
        sa.Column("summary", JSONB),
    )
    op.create_table(
        "test_results",
        _id(),
        sa.Column("run_id", sa.Integer, sa.ForeignKey("validation_runs.id"), nullable=False),
        sa.Column("test_id", sa.String, nullable=False),
        sa.Column("status", _enum("PASS", "WARN", "FAIL", "NA", name="teststatus"), nullable=False),
        sa.Column("value", sa.Float),
        sa.Column("threshold", sa.Text),  # a rule in words (spec 10.6)
        sa.Column("details", JSONB),
    )
    op.create_table(
        "findings",
        _id(),
        sa.Column("model_id", sa.Integer, sa.ForeignKey("models.id"), nullable=False),
        sa.Column("version_id", sa.Integer, sa.ForeignKey("model_versions.id")),
        sa.Column(
            "source", _enum("VALIDATION", "MONITORING", name="findingsource"), nullable=False
        ),
        sa.Column("severity", _enum(*LEVEL, name="severity"), nullable=False),
        sa.Column("title", sa.String, nullable=False),
        sa.Column("detail", sa.Text, nullable=False),
        sa.Column("status", _enum("OPEN", "CLOSED", name="findingstatus"), nullable=False),
        _ts("opened_at"),
        _ts("closed_at", now=False),
        sa.Column("closed_by", sa.String),
        sa.Column("resolution", sa.Text),
    )
    op.create_table(
        "approvals",
        _id(),
        sa.Column("version_id", sa.Integer, sa.ForeignKey("model_versions.id"), nullable=False),
        sa.Column("approver", sa.String, nullable=False),
        sa.Column("decision", _enum("APPROVE", "REJECT", name="approvaldecision"), nullable=False),
        sa.Column("conditions", sa.Text),
        _ts("decided_at"),
        sa.Column("revalidate_by_sim_day", sa.Integer),
    )
    op.create_table(
        "audit_log",
        _id(),
        _ts("at"),
        sa.Column("actor", sa.String, nullable=False),
        sa.Column("action", sa.String, nullable=False),
        sa.Column("entity", sa.String, nullable=False),
        sa.Column("entity_id", sa.Integer, nullable=False),
        sa.Column("payload", JSONB, nullable=False),
    )
    op.execute(
        """
        CREATE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'audit_log is append-only: % refused', TG_OP; END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log
          FOR EACH ROW EXECUTE FUNCTION audit_log_append_only()
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
          FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only()
        """
    )


def downgrade() -> None:
    for t in (
        "audit_log",
        "approvals",
        "findings",
        "test_results",
        "validation_runs",
        "model_versions",
        "models",
    ):
        op.drop_table(t)
    op.execute("DROP FUNCTION audit_log_append_only()")
