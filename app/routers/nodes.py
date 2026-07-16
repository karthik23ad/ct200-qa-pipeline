from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.db.database import get_db
from app.models.models import Document, DocumentVersion, Node
from app.schemas.schemas import NodeOut, NodeWithChildren, DiffResponse

router = APIRouter(tags=["nodes"])


def _resolve_version(db: Session, document_id: int, version: Optional[int]) -> DocumentVersion:
    q = db.query(DocumentVersion).filter(DocumentVersion.document_id == document_id)
    if version is not None:
        v = q.filter(DocumentVersion.version_number == version).first()
    else:
        v = q.order_by(DocumentVersion.version_number.desc()).first()
    if v is None:
        raise HTTPException(404, "Document/version not found")
    return v


@router.get("/documents/{document_id}/sections", response_model=list[NodeOut])
def list_top_level_sections(
    document_id: int,
    version: Optional[int] = Query(None, description="Version number; defaults to latest"),
    db: Session = Depends(get_db),
):
    v = _resolve_version(db, document_id, version)
    nodes = (
        db.query(Node)
        .filter(Node.version_id == v.id, Node.parent_id.is_(None))
        .order_by(Node.order_index)
        .all()
    )
    return [_to_node_out(n) for n in nodes]


@router.get("/nodes/{node_id}", response_model=NodeWithChildren)
def get_node(node_id: int, db: Session = Depends(get_db)):
    node = db.query(Node).filter(Node.id == node_id).first()
    if node is None:
        raise HTTPException(404, "Node not found")
    children = (
        db.query(Node)
        .filter(Node.parent_id == node.id)
        .order_by(Node.order_index)
        .all()
    )
    out = _to_node_out(node).model_dump()
    out["children"] = [_to_node_out(c) for c in children]
    return out


@router.get("/search", response_model=list[NodeOut])
def search_nodes(
    q: str,
    document_id: Optional[int] = None,
    version: Optional[int] = None,
    db: Session = Depends(get_db),
):
    query = db.query(Node)
    if document_id is not None:
        v = _resolve_version(db, document_id, version)
        query = query.filter(Node.version_id == v.id)
    like = f"%{q}%"
    query = query.filter((Node.heading.ilike(like)) | (Node.body_text.ilike(like)))
    return [_to_node_out(n) for n in query.limit(50).all()]


@router.get("/nodes/{node_id}/diff", response_model=DiffResponse)
def node_diff(node_id: int, db: Session = Depends(get_db)):
    """
    Given a node ID, find whether its logical section has changed across
    versions. Compares this node's version against the immediately
    adjacent version (older if this is latest, newer if this is not).
    """
    node = db.query(Node).filter(Node.id == node_id).first()
    if node is None:
        raise HTTPException(404, "Node not found")

    version = db.query(DocumentVersion).filter(DocumentVersion.id == node.version_id).first()
    other_version = (
        db.query(DocumentVersion)
        .filter(
            DocumentVersion.document_id == version.document_id,
            DocumentVersion.version_number == version.version_number + 1,
        )
        .first()
    )
    if other_version is None:
        other_version = (
            db.query(DocumentVersion)
            .filter(
                DocumentVersion.document_id == version.document_id,
                DocumentVersion.version_number == version.version_number - 1,
            )
            .first()
        )

    if other_version is None:
        return DiffResponse(
            logical_id=node.logical_id, changed=False,
            old_version=version.version_number, new_version=None,
            summary="Only one version of this document exists; nothing to compare against.",
        )

    other_node = (
        db.query(Node)
        .filter(Node.version_id == other_version.id, Node.logical_id == node.logical_id)
        .first()
    )

    if version.version_number > other_version.version_number:
        newer, newer_vnum = node, version.version_number
        older, older_vnum = other_node, other_version.version_number
    else:
        newer, newer_vnum = other_node, other_version.version_number
        older, older_vnum = node, version.version_number

    if other_node is None:
        summary = (
            f"This node does not exist in version {other_version.version_number}; "
            f"it was likely added or removed."
        )
        return DiffResponse(
            logical_id=node.logical_id, changed=True,
            old_version=older_vnum if older else None,
            new_version=newer_vnum if newer else None,
            old_heading=older.heading if older else None,
            new_heading=newer.heading if newer else None,
            summary=summary,
        )

    changed = newer.content_hash != older.content_hash
    summary = (
        "No change detected between versions."
        if not changed else
        f"Content changed between v{older_vnum} and v{newer_vnum}."
        + (f" Heading also changed: '{older.heading}' -> '{newer.heading}'."
           if older.heading != newer.heading else "")
    )
    return DiffResponse(
        logical_id=node.logical_id, changed=changed,
        old_version=older_vnum, new_version=newer_vnum,
        old_heading=older.heading, new_heading=newer.heading,
        old_hash=older.content_hash, new_hash=newer.content_hash,
        summary=summary,
    )


def _to_node_out(n: Node) -> NodeOut:
    return NodeOut(
        id=n.id, logical_id=n.logical_id, heading=n.heading, level=n.level,
        body_text=n.body_text, content_hash=n.content_hash, parent_id=n.parent_id,
        order_index=n.order_index, path=n.path, is_table=bool(n.is_table),
    )
