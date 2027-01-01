"""use the new application name as the default sender name

Revision ID: 20270101_app_name
Revises: 20270101_word_count
Create Date: 2027-01-01 16:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20270101_app_name'
down_revision: Union[str, None] = '20270101_word_count'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

settings = sa.table('settings', sa.column('smtp_from_name', sa.String))


def _rename(old: str, new: str) -> None:
    """Change the default and the rows that still have it. A name the user chose stays."""
    with op.batch_alter_table('settings', schema=None) as batch_op:
        batch_op.alter_column('smtp_from_name', existing_type=sa.String(length=255),
                              existing_nullable=False, server_default=new)
    op.execute(settings.update().where(settings.c.smtp_from_name == old).values(smtp_from_name=new))


def upgrade() -> None:
    _rename('MuMuAINovel', 'AI Novel')


def downgrade() -> None:
    _rename('AI Novel', 'MuMuAINovel')
