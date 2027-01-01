"""add Vietnamese forms of address and their check in chapters

Revision ID: 20270102_address
Revises: 20270101_cover
Create Date: 2027-01-02 10:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20270102_address'
down_revision: Union[str, None] = '20270101_cover'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'address_terms',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('project_id', sa.String(length=36), nullable=False),
        sa.Column('speaker_id', sa.String(length=36), nullable=False, comment='说话人'),
        sa.Column('listener_id', sa.String(length=36), nullable=False, comment='听话人'),
        sa.Column('from_chapter', sa.Integer(), nullable=False, comment='从第几章开始使用'),
        sa.Column('own_terms', sa.String(length=100), nullable=False, comment='自称，逗号分隔，第一个最常用'),
        sa.Column('call_terms', sa.String(length=100), nullable=False, comment='对对方的称呼，逗号分隔，第一个最常用'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['speaker_id'], ['characters.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['listener_id'], ['characters.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'speaker_id', 'listener_id', 'from_chapter', name='uq_address_terms_pair'),
    )
    op.create_index(op.f('ix_address_terms_project_id'), 'address_terms', ['project_id'])
    op.add_column('chapters', sa.Column('address_check', sa.Text(), nullable=True,
                                        comment='称呼检查结果(JSON): 自动修正的句子和待确认的句子'))


def downgrade() -> None:
    op.drop_column('chapters', 'address_check')
    op.drop_index(op.f('ix_address_terms_project_id'), table_name='address_terms')
    op.drop_table('address_terms')
