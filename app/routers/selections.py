from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.db.database import get_db
from app.models.models import Node, Selection, SelectionNode
from app.schemas.schemas import SelectionCreate, SelectionOut

router = APIRouter(prefix="/selections", tags=["selections"])


@router.post("", response_model=SelectionOut)
def create_selection(payload: SelectionCreate, db: Session = Depends(get_db)):
    nodes = db.query(Node).filter(Node.id.in_(payload.node_ids)).all()
    found_ids = {n.id for n in nodes}
    missing = set(payload.node_ids) - found_ids
    if missing:
        raise HTTPException(400, f"Node IDs not found: {sorted(missing)}")

    selection = Selection(name=payload.name)
    db.add(selection)
    db.flush()

    for node_id in payload.node_ids:
        db.add(SelectionNode(selection_id=selection.id, node_id=node_id))

    db.commit()
    db.refresh(selection)

    return SelectionOut(
        id=selection.id, name=selection.name, created_at=selection.created_at,
        node_ids=payload.node_ids,
    )


@router.get("/{selection_id}", response_model=SelectionOut)
def get_selection(selection_id: int, db: Session = Depends(get_db)):
    selection = db.query(Selection).filter(Selection.id == selection_id).first()
    if selection is None:
        raise HTTPException(404, "Selection not found")
    node_ids = [link.node_id for link in selection.node_links]
    return SelectionOut(
        id=selection.id, name=selection.name, created_at=selection.created_at,
        node_ids=node_ids,
    )
