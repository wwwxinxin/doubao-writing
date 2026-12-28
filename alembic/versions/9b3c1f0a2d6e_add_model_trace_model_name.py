"""add model_name to model_traces

Revision ID: 9b3c1f0a2d6e
Revises: 4de3ec9e0e72
Create Date: 2026-12-28 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9b3c1f0a2d6e"
down_revision: Union[str, Sequence[str], None] = "4de3ec9e0e72"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("model_traces", sa.Column("model_name", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("model_traces", "model_name")