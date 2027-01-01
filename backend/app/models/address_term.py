"""人物称呼数据模型"""
import uuid

from sqlalchemy import Column, ForeignKey, Integer, String, UniqueConstraint

from app.database import Base


class AddressTerm(Base):
    """用户设定的越南语称呼（xưng hô）。没有记录的人物之间，称呼由关系、年龄和性别推出。"""
    __tablename__ = "address_terms"
    __table_args__ = (UniqueConstraint("project_id", "speaker_id", "listener_id", "from_chapter", name="uq_address_terms_pair"),)

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    speaker_id = Column(String(36), ForeignKey("characters.id", ondelete="CASCADE"), nullable=False, comment="说话人")
    listener_id = Column(String(36), ForeignKey("characters.id", ondelete="CASCADE"), nullable=False, comment="听话人")
    # People change how they address each other, for instance when strangers become lovers.
    from_chapter = Column(Integer, nullable=False, default=1, comment="从第几章开始使用")
    own_terms = Column(String(100), nullable=False, comment="自称，逗号分隔，第一个最常用")
    call_terms = Column(String(100), nullable=False, comment="对对方的称呼，逗号分隔，第一个最常用")
