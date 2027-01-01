"""add the origin of the people in a story and of single characters

Revision ID: 20270102_origin
Revises: 20270102_address
Create Date: 2027-01-02 11:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20270102_origin'
down_revision: Union[str, None] = '20270102_address'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('projects', sa.Column(
        'people_origin', sa.String(length=100), nullable=True,
                  comment='人物的族裔，角色没有单独填写时使用，供外貌描写和图像使用'))
    op.add_column('characters', sa.Column(
        'origin', sa.String(length=100), nullable=True,
                  comment='族裔，为空时与项目的设置相同'))


def downgrade() -> None:
    op.drop_column('characters', 'origin')
    op.drop_column('projects', 'people_origin')
