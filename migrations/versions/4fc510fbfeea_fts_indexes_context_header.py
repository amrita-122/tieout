"""fts indexes context header

Revision ID: 4fc510fbfeea
Revises: 792b8397ef84
Create Date: 2026-12-08 01:33:10.104717

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import pgvector.sqlalchemy


# revision identifiers, used by Alembic.
revision: str = '4fc510fbfeea'
down_revision: Union[str, Sequence[str], None] = '792b8397ef84'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW = "to_tsvector('english', coalesce(context_header, '') || ' ' || content)"
OLD = "to_tsvector('english', content)"


def _set_tsv(expr: str) -> None:
    op.drop_index("ix_chunks_tsv", table_name="chunks")
    op.drop_column("chunks", "tsv")
    op.add_column(
        "chunks",
        sa.Column("tsv", postgresql.TSVECTOR(), sa.Computed(expr, persisted=True), nullable=True),
    )
    op.create_index("ix_chunks_tsv", "chunks", ["tsv"], unique=False, postgresql_using="gin")


def upgrade() -> None:
    """ADR 0021: FTS indexes the context header as well as the content."""
    _set_tsv(NEW)


def downgrade() -> None:
    _set_tsv(OLD)
