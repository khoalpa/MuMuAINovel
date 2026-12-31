"""count words instead of characters for chapters that are not Chinese

Revision ID: 20270101_word_count
Revises: 20260914_knowledge
Create Date: 2027-01-01 10:00:00

"""
import re
from typing import Callable, Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20270101_word_count'
down_revision: Union[str, None] = '20260914_knowledge'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CJK = re.compile("[\u3040-\u30ff\u3400-\u9fff]")

chapters = sa.table(
    'chapters',
    sa.column('id', sa.String), sa.column('project_id', sa.String),
    sa.column('content', sa.Text), sa.column('word_count', sa.Integer),
)
projects = sa.table('projects', sa.column('id', sa.String), sa.column('current_words', sa.Integer))


def _count_words(text: str) -> int:
    """Copy of prompt_language.count_words, so that later changes there do not alter this step."""
    words = len(text.split())
    return len(text) if len(_CJK.findall(text)) >= max(words, 1) else words


def _recount(old: Callable[[str], int], new: Callable[[str], int]) -> None:
    """Change only counts that equal the old measure, and move project totals by the same amount."""
    connection = op.get_bind()
    changes: dict[str, int] = {}
    for chapter_id in connection.execute(sa.select(chapters.c.id)).scalars().all():
        row = connection.execute(sa.select(chapters).where(chapters.c.id == chapter_id)).one()
        content = row.content or ""
        count = new(content)
        if row.word_count == count or row.word_count != old(content):
            continue
        connection.execute(chapters.update().where(chapters.c.id == chapter_id).values(word_count=count))
        changes[row.project_id] = changes.get(row.project_id, 0) + count - row.word_count
    for project_id, change in changes.items():
        total = connection.execute(sa.select(projects.c.current_words).where(projects.c.id == project_id)).scalar()
        connection.execute(
            projects.update().where(projects.c.id == project_id).values(current_words=max(0, (total or 0) + change))
        )


def upgrade() -> None:
    _recount(old=len, new=_count_words)


def downgrade() -> None:
    _recount(old=_count_words, new=len)
