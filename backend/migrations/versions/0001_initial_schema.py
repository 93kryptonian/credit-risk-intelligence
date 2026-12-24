"""initial schema

Revision ID: 0001
Revises:
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "applicants",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("external_ref", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("external_ref"),
    )
    op.create_table(
        "demo_history_profiles",
        sa.Column("profile_key", sa.String(length=48), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("aggregates", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("schema_version", sa.String(length=16), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("profile_key"),
    )
    op.create_table(
        "override_reasons",
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("description", sa.String(length=120), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("code"),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("role in ('analyst','administrator')", name="users_role_check"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
    )
    op.create_table(
        "loan_applications",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("reference", sa.String(length=24), nullable=False),
        sa.Column("applicant_id", sa.UUID(), nullable=False),
        sa.Column("product", sa.String(length=32), nullable=False),
        sa.Column("purpose", sa.String(length=48), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("assigned_to", sa.UUID(), nullable=True),
        sa.Column("form", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("attributes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("input_schema_version", sa.String(length=16), nullable=False),
        sa.Column("completeness", sa.Float(), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status in ('SUBMITTED','SCORING_FAILED','AWAITING_REVIEW','IN_REVIEW','RECOMMENDATION_RECORDED','INFORMATION_REQUESTED')",
            name="loan_applications_status_check",
        ),
        sa.ForeignKeyConstraint(
            ["applicant_id"],
            ["applicants.id"],
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference"),
    )
    op.create_index("ix_loan_applications_assigned", "loan_applications", ["assigned_to"], unique=False)
    op.create_index(
        "ix_loan_applications_status_submitted", "loan_applications", ["status", "submitted_at"], unique=False
    )
    op.create_table(
        "model_versions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("model_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=16), nullable=False),
        sa.Column("family", sa.String(length=32), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("manifest_sha256", sa.String(length=64), nullable=False),
        sa.Column("bundle_path", sa.Text(), nullable=False),
        sa.Column("contract_version", sa.String(length=16), nullable=False),
        sa.Column("offline_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("description", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("registered_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("role in ('champion','challenger')", name="model_versions_role_check"),
        sa.ForeignKeyConstraint(
            ["registered_by"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("model_id", "version", name="uq_model_versions_model_version"),
    )
    op.create_index(
        "uq_model_versions_active_role",
        "model_versions",
        ["role"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "risk_rule_sets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("rule_set_key", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("document_sha256", sa.String(length=64), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rule_set_key", "version", name="uq_risk_rule_sets_key_version"),
    )
    op.create_index(
        "uq_risk_rule_sets_active",
        "risk_rule_sets",
        ["rule_set_key"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "credit_assessments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("application_id", sa.UUID(), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("model_set_hash", sa.String(length=64), nullable=False),
        sa.Column("contract_version", sa.String(length=16), nullable=False),
        sa.Column("completeness", sa.Float(), nullable=False),
        sa.Column("segments", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("champion_pd", sa.Float(), nullable=False),
        sa.Column("credit_score", sa.Integer(), nullable=False),
        sa.Column("rule_set_id", sa.UUID(), nullable=False),
        sa.Column("risk_band", sa.String(length=2), nullable=False),
        sa.Column("review_flags", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("system_suggestion", sa.String(length=8), nullable=False),
        sa.Column("priority_key", sa.String(length=64), nullable=False),
        sa.Column("rule_trace", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("superseded_by", sa.UUID(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "system_suggestion in ('APPROVE','REFER','DECLINE')", name="assessments_suggestion_check"
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["loan_applications.id"],
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["rule_set_id"],
            ["risk_rule_sets.id"],
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by"],
            ["credit_assessments.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "application_id", "input_hash", "model_set_hash", "rule_set_id", name="uq_assessment_identity"
        ),
    )
    op.create_index(
        "ix_credit_assessments_band_created", "credit_assessments", ["risk_band", "created_at"], unique=False
    )
    op.create_index(
        "one_current_assessment",
        "credit_assessments",
        ["application_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "credit_history_snapshots",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("application_id", sa.UUID(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("aggregates", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("schema_version", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["loan_applications.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("application_id"),
    )
    op.create_table(
        "assessment_model_results",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("assessment_id", sa.UUID(), nullable=False),
        sa.Column("model_version_id", sa.UUID(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("pd", sa.Float(), nullable=False),
        sa.Column("raw_score", sa.Float(), nullable=False),
        sa.Column("input_completeness", sa.Float(), nullable=False),
        sa.Column("out_of_range_features", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("explanation", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason_codes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["assessment_id"],
            ["credit_assessments.id"],
        ),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["model_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assessment_id", "role", name="uq_model_result_role"),
    )
    op.create_index(
        "ix_model_results_version", "assessment_model_results", ["model_version_id"], unique=False
    )
    op.create_table(
        "recommendations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("application_id", sa.UUID(), nullable=False),
        sa.Column("assessment_id", sa.UUID(), nullable=False),
        sa.Column("analyst_id", sa.UUID(), nullable=False),
        sa.Column("recommendation", sa.String(length=24), nullable=False),
        sa.Column("system_suggestion", sa.String(length=8), nullable=False),
        sa.Column("is_override", sa.Boolean(), nullable=False),
        sa.Column("override_reason_code", sa.String(length=40), nullable=True),
        sa.Column("justification", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "recommendation in ('APPROVE','DECLINE','REQUEST_INFORMATION')", name="recommendation_value_check"
        ),
        sa.CheckConstraint(
            "NOT is_override OR (override_reason_code IS NOT NULL AND justification IS NOT NULL AND length(trim(justification)) > 0)",
            name="override_needs_reason_and_justification",
        ),
        sa.ForeignKeyConstraint(
            ["analyst_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["loan_applications.id"],
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id"],
            ["credit_assessments.id"],
        ),
        sa.ForeignKeyConstraint(
            ["override_reason_code"],
            ["override_reasons.code"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_recommendations_application", "recommendations", ["application_id", "recorded_at"], unique=False
    )
    op.create_table(
        "review_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("application_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column("assessment_id", sa.UUID(), nullable=True),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["loan_applications.id"],
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id"],
            ["credit_assessments.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_review_events_application", "review_events", ["application_id", "occurred_at"], unique=False
    )

    # Human-readable references (APP-000001, APL-000001).
    op.execute("CREATE SEQUENCE applicant_ref_seq START 1")
    op.execute("CREATE SEQUENCE application_ref_seq START 1")

    # Insert-only history. The application role cannot rewrite what was recorded:
    # recommendations, review events and per-model results reject UPDATE and DELETE;
    # an assessment may only have `is_current` and `superseded_by` changed.
    op.execute("""
        CREATE FUNCTION reject_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is insert-only (% rejected)', TG_TABLE_NAME, TG_OP USING ERRCODE = 'restrict_violation';
        END $$;
    """)
    for table in ("recommendations", "review_events", "assessment_model_results"):
        op.execute(f"""
            CREATE TRIGGER {table}_insert_only BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION reject_change()
        """)
    op.execute("""
        CREATE FUNCTION assessment_limited_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'credit_assessments is insert-only (DELETE rejected)' USING ERRCODE = 'restrict_violation';
            END IF;
            IF (to_jsonb(NEW) - 'is_current' - 'superseded_by') IS DISTINCT FROM
               (to_jsonb(OLD) - 'is_current' - 'superseded_by') THEN
                RAISE EXCEPTION 'credit_assessments is insert-only (only is_current and superseded_by may change)'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$;
    """)
    op.execute("""
        CREATE TRIGGER credit_assessments_limited_update BEFORE UPDATE OR DELETE ON credit_assessments
        FOR EACH ROW EXECUTE FUNCTION assessment_limited_update()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS credit_assessments_limited_update ON credit_assessments")
    op.execute("DROP FUNCTION IF EXISTS assessment_limited_update()")
    for table in ("recommendations", "review_events", "assessment_model_results"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_insert_only ON {table}")
    op.execute("DROP FUNCTION IF EXISTS reject_change()")
    op.execute("DROP SEQUENCE IF EXISTS application_ref_seq")
    op.execute("DROP SEQUENCE IF EXISTS applicant_ref_seq")
    op.drop_index("ix_review_events_application", table_name="review_events")
    op.drop_table("review_events")
    op.drop_index("ix_recommendations_application", table_name="recommendations")
    op.drop_table("recommendations")
    op.drop_index("ix_model_results_version", table_name="assessment_model_results")
    op.drop_table("assessment_model_results")
    op.drop_table("credit_history_snapshots")
    op.drop_index(
        "one_current_assessment", table_name="credit_assessments", postgresql_where=sa.text("is_current")
    )
    op.drop_index("ix_credit_assessments_band_created", table_name="credit_assessments")
    op.drop_table("credit_assessments")
    op.drop_index("uq_risk_rule_sets_active", table_name="risk_rule_sets", postgresql_where=sa.text("active"))
    op.drop_table("risk_rule_sets")
    op.drop_index(
        "uq_model_versions_active_role", table_name="model_versions", postgresql_where=sa.text("active")
    )
    op.drop_table("model_versions")
    op.drop_index("ix_loan_applications_status_submitted", table_name="loan_applications")
    op.drop_index("ix_loan_applications_assigned", table_name="loan_applications")
    op.drop_table("loan_applications")
    op.drop_table("users")
    op.drop_table("override_reasons")
    op.drop_table("demo_history_profiles")
    op.drop_table("applicants")
