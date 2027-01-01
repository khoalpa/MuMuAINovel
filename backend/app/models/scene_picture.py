"""场景图像数据模型"""
import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, String, Text

from app.database import Base


class ScenePicture(Base):
    """场景图像表，图像文件保存在 storage/generated_scenes"""
    __tablename__ = "scene_pictures"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    # Chapters are deleted whenever the outline is rebuilt. The pictures stay, as pictures of the project.
    chapter_id = Column(String(36), ForeignKey("chapters.id", ondelete="SET NULL"), comment="所属章节")
    character_ids = Column(Text, comment="出场角色和组织的ID(JSON)")
    description = Column(Text, nullable=False, comment="场景描述")
    # Not the clock of the database: it has whole seconds in SQLite, and the newest picture comes first.
    created_at = Column(DateTime, default=datetime.now, nullable=False, comment="创建时间")
