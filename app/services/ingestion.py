import uuid
from sqlalchemy.orm import Session
from app.models.models import Document, DocumentVersion, Node
from app.services.pdf_parser import parse_pdf
from app.services.version_matcher import match_versions


def _get_or_create_document(db: Session, name: str) -> Document:
    doc = db.query(Document).filter(Document.name == name).first()
    if doc is None:
        doc = Document(name=name)
        db.add(doc)
        db.flush()
    return doc


def ingest_pdf(db: Session, pdf_path: str, document_name: str, source_filename: str):
    document = _get_or_create_document(db, document_name)

    last_version = (
        db.query(DocumentVersion)
        .filter(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_number.desc())
        .first()
    )
    new_version_number = (last_version.version_number + 1) if last_version else 1

    new_version = DocumentVersion(
        document_id=document.id,
        version_number=new_version_number,
        source_filename=source_filename,
    )
    db.add(new_version)
    db.flush()

    raw_nodes = parse_pdf(pdf_path)
    stats = {"new": 0, "changed": 0, "unchanged": 0, "removed": 0}

    if last_version is None:
        created = _persist_first_version(db, new_version.id, raw_nodes)
        stats["new"] = len(created)
    else:
        old_db_nodes = db.query(Node).filter(Node.version_id == last_version.id).all()
        id_to_logical = {n.id: n.logical_id for n in old_db_nodes}
        old_dicts = [
            {
                "id": n.id,
                "logical_id": n.logical_id,
                "heading": n.heading,
                "numbering_prefix": n.numbering_prefix,
                "content_hash": n.content_hash,
                "parent_logical_id": id_to_logical.get(n.parent_id) if n.parent_id else None,
            }
            for n in old_db_nodes
        ]
        created, removed = _persist_matched_version(db, new_version.id, raw_nodes, old_dicts)
        for c in created:
            stats[c["_match_status"]] += 1
        stats["removed"] = len(removed)

    db.commit()
    return new_version, stats


def _persist_first_version(db: Session, version_id: int, raw_nodes):
    index_to_db_id = {}
    created = []
    for i, rn in enumerate(raw_nodes):
        parent_db_id = index_to_db_id.get(rn["parent_index"]) if rn["parent_index"] is not None else None
        node = Node(
            version_id=version_id,
            logical_id=str(uuid.uuid4()),
            heading=rn["heading"],
            level=rn["level"],
            body_text=rn["body_text"],
            content_hash=rn["content_hash"],
            numbering_prefix=rn.get("numbering_prefix"),
            is_table=1 if rn["is_table"] else 0,
            parent_id=parent_db_id,
            order_index=rn["order_index"],
            path=rn["path"],
        )
        db.add(node)
        db.flush()
        index_to_db_id[i] = node.id
        created.append(node)
    return created


def _persist_matched_version(db: Session, version_id: int, raw_nodes, old_dicts):
    """
    Walks raw_nodes in order (parents always appear before their children,
    guaranteed by the parser's append order), resolving each node's
    parent_logical_id top-down, then matches it against old_dicts one at a
    time so children can be matched using their already-resolved parent.
    """
    index_to_logical_id = {}
    index_to_db_id = {}
    annotated = []

    for i, rn in enumerate(raw_nodes):
        parent_logical = (
            index_to_logical_id.get(rn["parent_index"]) if rn["parent_index"] is not None else None
        )
        rn = dict(rn)
        rn["parent_logical_id"] = parent_logical

        matched_list, _ = match_versions(old_dicts, [rn])
        resolved = matched_list[0]
        if resolved["logical_id"] is None:
            resolved["logical_id"] = str(uuid.uuid4())

        index_to_logical_id[i] = resolved["logical_id"]
        rn["logical_id"] = resolved["logical_id"]
        rn["_match_status"] = resolved["match_status"]
        annotated.append(rn)

    created = []
    for i, rn in enumerate(annotated):
        parent_db_id = index_to_db_id.get(rn["parent_index"]) if rn["parent_index"] is not None else None
        node = Node(
            version_id=version_id,
            logical_id=rn["logical_id"],
            heading=rn["heading"],
            level=rn["level"],
            body_text=rn["body_text"],
            content_hash=rn["content_hash"],
            numbering_prefix=rn.get("numbering_prefix"),
            is_table=1 if rn["is_table"] else 0,
            parent_id=parent_db_id,
            order_index=rn["order_index"],
            path=rn["path"],
        )
        db.add(node)
        db.flush()
        index_to_db_id[i] = node.id
        created.append({"node": node, "_match_status": rn["_match_status"]})

    matched_logical_ids = {c["node"].logical_id for c in created if c["_match_status"] != "new"}
    old_logical_ids = {o["logical_id"] for o in old_dicts}
    removed = old_logical_ids - matched_logical_ids

    return created, removed
