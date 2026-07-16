import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, Text, ForeignKey, DateTime, UniqueConstraint
)
from sqlalchemy.orm import relationship
from app.db.database import Base


def _uuid():
    return str(uuid.uuid4())


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    versions = relationship("DocumentVersion", back_populates="document")


class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=False)
    version_number = Column(Integer, nullable=False)
    source_filename = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    document = relationship("Document", back_populates="versions")
    nodes = relationship("Node", back_populates="version")

    __table_args__ = (UniqueConstraint("document_id", "version_number", name="uq_doc_version"),)


class Node(Base):
    """
    One row per (logical section, version). The same real-world section
    appears as multiple rows across versions, all sharing `logical_id`.
    `logical_id` is what version-matching assigns; it's how we know
    "2.2 Precautions" in v1 and "2.2 Usage Precautions" in v2 are the
    same underlying node even though the heading text changed.
    """
    __tablename__ = "nodes"

    id = Column(Integer, primary_key=True)
    version_id = Column(Integer, ForeignKey("document_versions.id"), nullable=False)
    logical_id = Column(String, default=_uuid, nullable=False, index=True)

    heading = Column(String, nullable=False)
    level = Column(Integer, nullable=False)  # 1 = top-level, 2 = subsection, etc.
    body_text = Column(Text, default="")
    content_hash = Column(String, nullable=False, index=True)
    numbering_prefix = Column(String, nullable=True)  # e.g. "2.2" extracted from heading, if present
    is_table = Column(Integer, default=0)  # 0/1 flag - table nodes hold formatted table text

    parent_id = Column(Integer, ForeignKey("nodes.id"), nullable=True)
    order_index = Column(Integer, nullable=False)
    path = Column(String, nullable=False)  # human-readable path e.g. "4 > 4.2 Troubleshooting"

    version = relationship("DocumentVersion", back_populates="nodes")
    children = relationship("Node", backref="parent", remote_side=[id])


class Selection(Base):
    __tablename__ = "selections"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    node_links = relationship("SelectionNode", back_populates="selection")


class SelectionNode(Base):
    """
    Pins a selection to specific (node_id, version) pairs. Because Node
    rows are already version-specific, pinning to node_id IS pinning to
    a version - re-ingestion creates new Node rows and never touches
    old ones, so old selections keep resolving to the exact original text.
    """
    __tablename__ = "selection_nodes"

    id = Column(Integer, primary_key=True)
    selection_id = Column(Integer, ForeignKey("selections.id"), nullable=False)
    node_id = Column(Integer, ForeignKey("nodes.id"), nullable=False)

    selection = relationship("Selection", back_populates="node_links")
    node = relationship("Node")
