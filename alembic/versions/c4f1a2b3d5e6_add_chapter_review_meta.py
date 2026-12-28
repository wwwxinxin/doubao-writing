"""add meta_json to chapter_reviews

Revision ID: c4f1a2b3d5e6
Revises: 9b3c1f0a2d6e
Create Date: 2026-12-28 20:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4f1a2b3d5e6"
down_revision: Union[str, Sequence[str], None] = "9b3c1f0a2d6e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chapter_reviews",
        sa.Column("meta_json", sa.String(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("chapter_reviews", "meta_json")