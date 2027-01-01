"""add scene pictures, the picture style of a project and uploaded portraits

Revision ID: 20270101_scenes
Revises: 20270101_portrait
Create Date: 2027-01-01 20:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20270101_scenes'
down_revision: Union[str, None] = '20270101_portrait'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('picture_style', sa.Text(), nullable=True,
                                        comment='角色和场景图像的画风，为空时使用默认画风'))
    op.add_column('characters', sa.Column('avatar_uploaded', sa.Boolean(), nullable=False, server_default=sa.false(),
                                          comment='图像由用户上传，重新绘制全部图像时保留'))
    op.create_table(
        'scene_pictures',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('project_id', sa.String(length=36), nullable=False),
        sa.Column('chapter_id', sa.String(length=36), nullable=True, comment='所属章节'),
        sa.Column('character_ids', sa.Text(), nullable=True, comment='出场角色和组织的ID(JSON)'),
        sa.Column('description', sa.Text(), nullable=False, comment='场景描述'),
        sa.Column('created_at', sa.DateTime(), nullable=False, comment='创建时间'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['chapter_id'], ['chapters.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_scene_pictures_project_id'), 'scene_pictures', ['project_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_scene_pictures_project_id'), table_name='scene_pictures')
    op.drop_table('scene_pictures')
    op.drop_column('characters', 'avatar_uploaded')
    op.drop_column('projects', 'picture_style')
