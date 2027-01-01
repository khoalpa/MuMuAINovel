"""add the picture description that the user changed

Revision ID: 20270101_portrait
Revises: 20270101_app_name
Create Date: 2027-01-01 19:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20270101_portrait'
down_revision: Union[str, None] = '20270101_app_name'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('characters', sa.Column('avatar_prompt', sa.Text(), nullable=True,
                                          comment='用户修改过的图像描述，为空时根据角色资料生成'))


def downgrade() -> None:
    op.drop_column('characters', 'avatar_prompt')
