"""Add assessment, invite, attempt, draft, submission, gradejob, grade, and integrityevent tables.

Revision ID: 0003_assessments_and_grading
Revises: 0002_authoring_and_gates
Create Date: 2026-12-28
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0003_assessments_and_grading"
down_revision = "0002_authoring_and_gates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assessment",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("instructions", sa.String(), nullable=False, server_default=""),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("opens_at", sa.DateTime(), nullable=True),
        sa.Column("closes_at", sa.DateTime(), nullable=True),
        sa.Column("allowed_languages", sa.JSON(), nullable=False),
        sa.Column("show_score_to_candidate", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_assessment_owner_id", "assessment", ["owner_id"], unique=False)

    op.create_table(
        "assessmentquestion",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("assessment_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("points_weight", sa.Float(), nullable=False, server_default="1.0"),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessment.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assessment_id", "question_id", name="uq_assessmentquestion_pair"),
    )
    op.create_index("ix_assessmentquestion_assessment_id", "assessmentquestion", ["assessment_id"], unique=False)
    op.create_index("ix_assessmentquestion_question_id", "assessmentquestion", ["question_id"], unique=False)

    op.create_table(
        "invite",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("assessment_id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("label", sa.String(length=200), nullable=True),
        sa.Column("token", sa.String(length=128), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessment.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_invite_assessment_id", "invite", ["assessment_id"], unique=False)
    op.create_index("ix_invite_token", "invite", ["token"], unique=True)

    op.create_table(
        "attempt",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("invite_id", sa.Integer(), nullable=False),
        sa.Column("assessment_id", sa.Integer(), nullable=False),
        sa.Column("candidate_name", sa.String(length=200), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("deadline", sa.DateTime(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.ForeignKeyConstraint(["invite_id"], ["invite.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessment.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_attempt_invite_id", "attempt", ["invite_id"], unique=True)
    op.create_index("ix_attempt_assessment_id", "attempt", ["assessment_id"], unique=False)
    op.create_index("ix_attempt_status", "attempt", ["status"], unique=False)

    op.create_table(
        "draft",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("attempt_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=30), nullable=False),
        sa.Column("code", sa.String(), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempt.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("attempt_id", "question_id", name="uq_draft_attempt_question"),
    )
    op.create_index("ix_draft_attempt_id", "draft", ["attempt_id"], unique=False)
    op.create_index("ix_draft_question_id", "draft", ["question_id"], unique=False)

    op.create_table(
        "submission",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("attempt_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=30), nullable=False),
        sa.Column("code", sa.String(), nullable=False, server_default=""),
        sa.Column("source", sa.String(length=20), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempt.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("attempt_id", "question_id", name="uq_submission_attempt_question"),
    )
    op.create_index("ix_submission_attempt_id", "submission", ["attempt_id"], unique=False)
    op.create_index("ix_submission_question_id", "submission", ["question_id"], unique=False)

    op.create_table(
        "gradejob",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("submission_id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["submission_id"], ["submission.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gradejob_submission_id", "gradejob", ["submission_id"], unique=True)
    op.create_index("ix_gradejob_state", "gradejob", ["state"], unique=False)

    op.create_table(
        "grade",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("submission_id", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["submission_id"], ["submission.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_grade_submission_id", "grade", ["submission_id"], unique=True)

    op.create_table(
        "integrityevent",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("attempt_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("client_timestamp", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempt.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_integrityevent_attempt_id", "integrityevent", ["attempt_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_integrityevent_attempt_id", table_name="integrityevent")
    op.drop_table("integrityevent")
    op.drop_index("ix_grade_submission_id", table_name="grade")
    op.drop_table("grade")
    op.drop_index("ix_gradejob_state", table_name="gradejob")
    op.drop_index("ix_gradejob_submission_id", table_name="gradejob")
    op.drop_table("gradejob")
    op.drop_index("ix_submission_question_id", table_name="submission")
    op.drop_index("ix_submission_attempt_id", table_name="submission")
    op.drop_table("submission")
    op.drop_index("ix_draft_question_id", table_name="draft")
    op.drop_index("ix_draft_attempt_id", table_name="draft")
    op.drop_table("draft")
    op.drop_index("ix_attempt_status", table_name="attempt")
    op.drop_index("ix_attempt_assessment_id", table_name="attempt")
    op.drop_index("ix_attempt_invite_id", table_name="attempt")
    op.drop_table("attempt")
    op.drop_index("ix_invite_token", table_name="invite")
    op.drop_index("ix_invite_assessment_id", table_name="invite")
    op.drop_table("invite")
    op.drop_index("ix_assessmentquestion_question_id", table_name="assessmentquestion")
    op.drop_index("ix_assessmentquestion_assessment_id", table_name="assessmentquestion")
    op.drop_table("assessmentquestion")
    op.drop_index("ix_assessment_owner_id", table_name="assessment")
    op.drop_table("assessment")
