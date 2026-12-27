"""Add authoring, verification gate, LLM usage fields and questionjob table.

Revision ID: 0002_authoring_and_gates
Revises: 0001_initial
Create Date: 2026-12-25
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0002_authoring_and_gates"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("question") as batch_op:
        batch_op.add_column(
            sa.Column("brute_force_solution", sa.String(), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column("gen_small_source", sa.String(), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column("validate_source", sa.String(), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column("raw_prompt", sa.String(), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column("verification_results", sa.JSON(), nullable=False, server_default="{}")
        )
        batch_op.add_column(
            sa.Column("llm_usage", sa.JSON(), nullable=False, server_default="[]")
        )

    op.create_table(
        "questionjob",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("step", sa.String(length=300), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_questionjob_owner_id", "questionjob", ["owner_id"], unique=False)
    op.create_index("ix_questionjob_question_id", "questionjob", ["question_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_questionjob_question_id", table_name="questionjob")
    op.drop_index("ix_questionjob_owner_id", table_name="questionjob")
    op.drop_table("questionjob")

    with op.batch_alter_table("question") as batch_op:
        batch_op.drop_column("llm_usage")
        batch_op.drop_column("verification_results")
        batch_op.drop_column("raw_prompt")
        batch_op.drop_column("validate_source")
        batch_op.drop_column("gen_small_source")
        batch_op.drop_column("brute_force_solution")
