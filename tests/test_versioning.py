"""
Unit tests for version-matching behavior: same logical node preserved
across an unchanged section, a renamed heading, and a genuinely new section.
Uses a temporary SQLite DB so tests don't touch ct200.db.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base
from app.models.models import Node
from app.services.ingestion import ingest_pdf

PDF_V1 = os.path.join(os.path.dirname(__file__), "..", "data", "ct200_manual.pdf")
PDF_V2 = os.path.join(os.path.dirname(__file__), "..", "data", "ct200_manual_v2.pdf")


@pytest.fixture
def db_session():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()
    engine.dispose()
    os.unlink(path)


def test_unchanged_node_keeps_same_logical_id_across_versions(db_session):
    ingest_pdf(db_session, PDF_V1, "CT-200 Manual", "v1.pdf")
    v2, stats = ingest_pdf(db_session, PDF_V2, "CT-200 Manual", "v2.pdf")

    v1_nodes = db_session.query(Node).filter(Node.version_id == 1).all()
    v2_nodes = db_session.query(Node).filter(Node.version_id == v2.id).all()

    v1_cleaning = [n for n in v1_nodes if n.heading == "4.1 Cleaning"][0]
    v2_cleaning = [n for n in v2_nodes if n.heading == "4.1 Cleaning"][0]

    assert v1_cleaning.logical_id == v2_cleaning.logical_id
    assert v1_cleaning.content_hash == v2_cleaning.content_hash
    assert stats["unchanged"] >= 1


def test_renamed_heading_with_same_numbering_is_matched_as_changed_not_new(db_session):
    """'2.2 Precautions' -> '2.2 Usage Precautions': same numbering prefix
    under the same parent, so it must be recognized as the SAME logical
    node with status 'changed', not treated as a delete+insert."""
    ingest_pdf(db_session, PDF_V1, "CT-200 Manual", "v1.pdf")
    v2, stats = ingest_pdf(db_session, PDF_V2, "CT-200 Manual", "v2.pdf")

    v1_nodes = db_session.query(Node).filter(Node.version_id == 1).all()
    v2_nodes = db_session.query(Node).filter(Node.version_id == v2.id).all()

    v1_precautions = [n for n in v1_nodes if n.heading == "2.2 Precautions"][0]
    v2_precautions = [n for n in v2_nodes if n.heading == "2.2 Usage Precautions"][0]

    assert v1_precautions.logical_id == v2_precautions.logical_id
    assert v1_precautions.content_hash != v2_precautions.content_hash
    assert stats["changed"] >= 1


def test_new_subsection_gets_a_fresh_logical_id_not_matched_to_anything(db_session):
    """v2 adds '4.3 Battery Replacement', which doesn't exist in v1 at all -
    it must get a brand new logical_id and be flagged 'new'."""
    ingest_pdf(db_session, PDF_V1, "CT-200 Manual", "v1.pdf")
    v2, stats = ingest_pdf(db_session, PDF_V2, "CT-200 Manual", "v2.pdf")

    v1_headings = {n.heading for n in db_session.query(Node).filter(Node.version_id == 1).all()}
    assert "4.3 Battery Replacement" not in v1_headings

    v2_nodes = db_session.query(Node).filter(Node.version_id == v2.id).all()
    battery_node = [n for n in v2_nodes if n.heading == "4.3 Battery Replacement"][0]

    all_v1_logical_ids = {
        n.logical_id for n in db_session.query(Node).filter(Node.version_id == 1).all()
    }
    assert battery_node.logical_id not in all_v1_logical_ids
    assert stats["new"] >= 1


def test_old_selection_still_resolves_to_original_text_after_reingestion(db_session):
    """This is the core versioning guarantee: a node row from v1 must never
    be mutated or deleted when v2 is ingested."""
    v1, _ = ingest_pdf(db_session, PDF_V1, "CT-200 Manual", "v1.pdf")
    v1_precautions_before = (
        db_session.query(Node)
        .filter(Node.version_id == v1.id, Node.heading == "2.2 Precautions")
        .first()
    )
    original_heading = v1_precautions_before.heading
    original_hash = v1_precautions_before.content_hash
    original_id = v1_precautions_before.id

    ingest_pdf(db_session, PDF_V2, "CT-200 Manual", "v2.pdf")

    v1_precautions_after = db_session.query(Node).filter(Node.id == original_id).first()
    assert v1_precautions_after.heading == original_heading
    assert v1_precautions_after.content_hash == original_hash
