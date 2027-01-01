"""章节数据模型"""
from sqlalchemy import Column, String, Text, Integer, DateTime, ForeignKey
from sqlalchemy.sql import func
from app.database import Base
import json
import uuid


class Chapter(Base):
    """章节表"""
    __tablename__ = "chapters"
    
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    chapter_number = Column(Integer, nullable=False, comment="章节序号")
    title = Column(String(200), nullable=False, comment="章节标题")
    content = Column(Text, comment="章节内容")
    summary = Column(Text, comment="章节摘要")
    word_count = Column(Integer, default=0, comment="字数统计")
    status = Column(String(20), default="draft", comment="章节状态")
    
    # 大纲关联字段（实现一对多关系）
    outline_id = Column(String(36), ForeignKey("outlines.id", ondelete="SET NULL"), nullable=True, comment="关联的大纲ID")
    sub_index = Column(Integer, default=1, comment="大纲下的子章节序号")
    
    # 大纲展开规划数据（JSON格式）
    expansion_plan = Column(Text, comment="展开规划详情(JSON): 包含key_events, character_focus, emotional_tone等")
    
    # 越南语对白的称呼检查结果（JSON格式）
    address_check = Column(Text, comment="称呼检查结果(JSON): 自动修正的句子和待确认的句子")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")
    
    @property
    def address_report(self):
        """称呼检查结果；之后被改写或删除的句子不再列出。没有检查过时为 None"""
        try:
            report = json.loads(self.address_check or "null")
        except ValueError:
            return None
        if not isinstance(report, dict):
            return None
        content = self.content or ""
        for kind in ("issues", "fixed"):
            report[kind] = [item for item in report.get(kind, []) if item.get("line") and item["line"] in content]
        report["ignored"] = [line for line in report.get("ignored", []) if line in content]
        return report

    @property
    def address_issue_count(self) -> int:
        """待用户确认的称呼问题数量"""
        report = self.address_report
        return len(report["issues"]) if report else 0

    def __repr__(self):
        return f"<Chapter(id={self.id}, chapter_number={self.chapter_number}, title={self.title}, outline_id={self.outline_id})>"