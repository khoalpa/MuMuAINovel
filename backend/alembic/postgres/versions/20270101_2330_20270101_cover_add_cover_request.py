"""remember the characters and the changed prompt of a cover

Revision ID: 20270101_cover
Revises: 20270101_scenes
Create Date: 2027-01-01 23:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20270101_cover'
down_revision: Union[str, None] = '20270101_scenes'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('cover_request', sa.Text(), nullable=True,
                                        comment='最近一次确认的封面选项(JSON)：角色和组织，以及用户修改过的提示词'))


def downgrade() -> None:
    op.drop_column('projects', 'cover_request')
