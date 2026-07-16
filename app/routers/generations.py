import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.db.database import get_db
from app.models.models import Selection, SelectionNode, Node
from app.schemas.schemas import (
    GenerateRequest, GenerationOut, TestCase, StalenessResponse, StalenessNodeStatus,
)
from app.services import tinydb_store
from app.services.llm_service import generate_test_cases

router = APIRouter(tags=["generations"])


@router.post("/selections/{selection_id}/generate", response_model=GenerationOut)
def generate(selection_id: int, payload: GenerateRequest, db: Session = Depends(get_db)):
    selection = db.query(Selection).filter(Selection.id == selection_id).first()
    if selection is None:
        raise HTTPException(404, "Selection not found")

    # Policy for duplicate submission: idempotent by default - if a successful
    # generation already exists for this selection, return it instead of
    # calling the LLM again (avoids burning API quota / cost on repeats and
    # keeps "submit twice" predictable). Pass force_new=true to override.
    if not payload.force_new:
        existing = tinydb_store.get_generations_by_selection(selection_id)
        successful = [g for g in existing if g["status"] == "success"]
        if successful:
            return _to_out(successful[-1])

    node_links = db.query(SelectionNode).filter(SelectionNode.selection_id == selection_id).all()
    node_ids = [link.node_id for link in node_links]
    nodes = db.query(Node).filter(Node.id.in_(node_ids)).all()
    nodes_by_id = {n.id: n for n in nodes}
    ordered_nodes = [nodes_by_id[nid] for nid in node_ids if nid in nodes_by_id]

    if not ordered_nodes:
        raise HTTPException(400, "Selection has no resolvable nodes")

    content = "\n\n".join(f"## {n.heading}\n{n.body_text}" for n in ordered_nodes)
    source_node_hashes = {str(n.id): n.content_hash for n in ordered_nodes}

    status, test_cases, error_detail = generate_test_cases(content, [n.id for n in ordered_nodes])

    record = {
        "id": str(uuid.uuid4()),
        "selection_id": selection_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "test_cases": [tc.model_dump() for tc in test_cases] if test_cases else [],
        "source_node_hashes": source_node_hashes,
        "source_node_ids": [n.id for n in ordered_nodes],
        "error_detail": error_detail,
    }
    tinydb_store.save_generation(record)

    if status == "generation_failed":
        raise HTTPException(502, f"LLM generation failed after retry: {error_detail}. "
                                  f"A failed-generation record was stored (id={record['id']}) "
                                  f"and can be retrieved for debugging.")

    return _to_out(record)


@router.get("/generations", response_model=list[GenerationOut])
def list_generations(selection_id: int = None, node_id: int = None):
    if selection_id is not None:
        results = tinydb_store.get_generations_by_selection(selection_id)
    elif node_id is not None:
        results = tinydb_store.get_generations_by_node(node_id)
    else:
        raise HTTPException(400, "Provide selection_id or node_id")
    return [_to_out(r) for r in results]


@router.get("/generations/{generation_id}", response_model=GenerationOut)
def get_generation(generation_id: str):
    record = tinydb_store.get_generation(generation_id)
    if record is None:
        raise HTTPException(404, "Generation not found")
    return _to_out(record)


@router.get("/generations/{generation_id}/staleness", response_model=StalenessResponse)
def staleness(generation_id: str, db: Session = Depends(get_db)):
    """
    For each node this generation was built from, compare the hash stored
    at generation time against that node's CURRENT content hash (latest
    version of the same logical_id). If they differ, or the logical node
    no longer exists, that node is stale.

    Known limitation (see APPROACH.md): this is a hash-equality check, not
    a semantic diff. A single-character wording fix and a changed safety
    threshold both flip the same "stale" flag - we treat all content
    changes as equally significant, and say so explicitly here rather
    than pretending to know which edits matter more.
    """
    record = tinydb_store.get_generation(generation_id)
    if record is None:
        raise HTTPException(404, "Generation not found")

    node_statuses = []
    any_stale = False

    for node_id_str, hash_at_gen in record["source_node_hashes"].items():
        node_id = int(node_id_str)
        original_node = db.query(Node).filter(Node.id == node_id).first()

        if original_node is None:
            node_statuses.append(StalenessNodeStatus(
                node_id=node_id, logical_id="unknown",
                heading_at_generation="(unknown - node row missing)",
                hash_at_generation=hash_at_gen, current_hash=None, status="deleted",
            ))
            any_stale = True
            continue

        # find the latest version's row for this logical_id
        from app.models.models import DocumentVersion
        latest_row = (
            db.query(Node)
            .join(DocumentVersion, Node.version_id == DocumentVersion.id)
            .filter(Node.logical_id == original_node.logical_id)
            .order_by(DocumentVersion.version_number.desc())
            .first()
        )

        if latest_row is None:
            status = "deleted"
            any_stale = True
            current_hash = None
        elif latest_row.content_hash != hash_at_gen:
            status = "stale"
            any_stale = True
            current_hash = latest_row.content_hash
        else:
            status = "fresh"
            current_hash = latest_row.content_hash

        node_statuses.append(StalenessNodeStatus(
            node_id=node_id, logical_id=original_node.logical_id,
            heading_at_generation=original_node.heading,
            hash_at_generation=hash_at_gen, current_hash=current_hash, status=status,
        ))

    return StalenessResponse(
        generation_id=generation_id,
        overall_status="stale" if any_stale else "fresh",
        nodes=node_statuses,
    )


def _to_out(record: dict) -> GenerationOut:
    return GenerationOut(
        id=record["id"], selection_id=record["selection_id"],
        created_at=record["created_at"], status=record["status"],
        test_cases=[TestCase(**tc) for tc in record.get("test_cases", [])],
        source_node_hashes=record.get("source_node_hashes", {}),
        error_detail=record.get("error_detail"),
    )
