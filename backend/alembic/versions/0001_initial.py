"""Initial user, question, and testcase tables.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-05
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("password_hash", sa.String(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_email", "user", ["email"], unique=True)

    op.create_table(
        "question",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("difficulty", sa.String(length=30), nullable=False),
        sa.Column("statement", sa.String(), nullable=False),
        sa.Column("input_format", sa.String(), nullable=False),
        sa.Column("output_format", sa.String(), nullable=False),
        sa.Column("constraints", sa.String(), nullable=False),
        sa.Column("starter", sa.String(), nullable=False),
        sa.Column("checker_kind", sa.String(length=20), nullable=False),
        sa.Column("custom_checker", sa.String(), nullable=True),
        sa.Column("generator_source", sa.String(), nullable=False),
        sa.Column("start_n", sa.Integer(), nullable=False),
        sa.Column("max_n", sa.Integer(), nullable=False),
        sa.Column("target_tier", sa.Integer(), nullable=False),
        sa.Column("rubric", sa.JSON(), nullable=False),
        sa.Column("reference_solution", sa.String(), nullable=False),
        sa.Column("reference_language", sa.String(length=30), nullable=False),
        sa.Column("samples", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_question_owner_id", "question", ["owner_id"], unique=False)

    op.create_table(
        "testcase",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("input_text", sa.String(), nullable=False),
        sa.Column("expected_output", sa.String(), nullable=False),
        sa.Column("is_sample", sa.Boolean(), nullable=False),
        sa.Column("origin", sa.String(length=20), nullable=False),
        sa.Column("order", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_testcase_question_id", "testcase", ["question_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_testcase_question_id", table_name="testcase")
    op.drop_table("testcase")
    op.drop_index("ix_question_owner_id", table_name="question")
    op.drop_table("question")
    op.drop_index("ix_user_email", table_name="user")
    op.drop_table("user")
