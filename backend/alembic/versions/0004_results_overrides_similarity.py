"""Add total_marks, similarity_threshold, draftrevision, auditlog, and non-unique grade index.

Revision ID: 0004_results_overrides_similarity
Revises: 0003_assessments_and_grading
Create Date: 2026-12-28
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0004_results_overrides_similarity"
down_revision = "0003_assessments_and_grading"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("assessment") as batch_op:
        batch_op.add_column(
            sa.Column("total_marks", sa.Float(), nullable=False, server_default="100.0")
        )
        batch_op.add_column(
            sa.Column("similarity_threshold", sa.Float(), nullable=False, server_default="0.85")
        )

    # Allow multiple Grade rows per submission so regrades preserve history.
    op.drop_index("ix_grade_submission_id", table_name="grade")
    op.create_index("ix_grade_submission_id", "grade", ["submission_id"], unique=False)

    op.create_table(
        "draftrevision",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("attempt_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=30), nullable=False),
        sa.Column("code", sa.String(), nullable=False, server_default=""),
        sa.Column("saved_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempt.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_draftrevision_attempt_id", "draftrevision", ["attempt_id"], unique=False)
    op.create_index("ix_draftrevision_question_id", "draftrevision", ["question_id"], unique=False)

    op.create_table(
        "auditlog",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("assessment_id", sa.Integer(), nullable=False),
        sa.Column("attempt_id", sa.Integer(), nullable=True),
        sa.Column("submission_id", sa.Integer(), nullable=True),
        sa.Column("question_id", sa.Integer(), nullable=True),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("original_score", sa.Float(), nullable=True),
        sa.Column("new_score", sa.Float(), nullable=True),
        sa.Column("max_score", sa.Float(), nullable=True),
        sa.Column("reason", sa.String(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessment.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempt.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submission_id"], ["submission.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"]),
        sa.ForeignKeyConstraint(["actor_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_auditlog_assessment_id", "auditlog", ["assessment_id"], unique=False)
    op.create_index("ix_auditlog_attempt_id", "auditlog", ["attempt_id"], unique=False)
    op.create_index("ix_auditlog_submission_id", "auditlog", ["submission_id"], unique=False)
    op.create_index("ix_auditlog_question_id", "auditlog", ["question_id"], unique=False)
    op.create_index("ix_auditlog_actor_id", "auditlog", ["actor_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_auditlog_actor_id", table_name="auditlog")
    op.drop_index("ix_auditlog_question_id", table_name="auditlog")
    op.drop_index("ix_auditlog_submission_id", table_name="auditlog")
    op.drop_index("ix_auditlog_attempt_id", table_name="auditlog")
    op.drop_index("ix_auditlog_assessment_id", table_name="auditlog")
    op.drop_table("auditlog")

    op.drop_index("ix_draftrevision_question_id", table_name="draftrevision")
    op.drop_index("ix_draftrevision_attempt_id", table_name="draftrevision")
    op.drop_table("draftrevision")

    op.drop_index("ix_grade_submission_id", table_name="grade")
    op.create_index("ix_grade_submission_id", "grade", ["submission_id"], unique=True)

    with op.batch_alter_table("assessment") as batch_op:
        batch_op.drop_column("similarity_threshold")
        batch_op.drop_column("total_marks")
