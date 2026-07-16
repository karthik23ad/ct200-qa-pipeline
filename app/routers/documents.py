import shutil
import tempfile
import os
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from sqlalchemy.orm import Session
from app.db.database import get_db
from app.models.models import Document, DocumentVersion
from app.schemas.schemas import IngestResponse, DocumentVersionOut
from app.services.ingestion import ingest_pdf

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("/ingest", response_model=IngestResponse)
def ingest_document(
    document_name: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """
    Ingest a PDF as a new version of `document_name`. If no document with
    that name exists yet, this creates version 1. If it exists, this adds
    the next version and runs version-matching against the previous one.
    """
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")

    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = tmp.name

    try:
        version, stats = ingest_pdf(db, tmp_path, document_name, file.filename)
    finally:
        os.unlink(tmp_path)

    node_count = stats["new"] + stats["changed"] + stats["unchanged"]
    return IngestResponse(
        document_id=version.document_id,
        version_id=version.id,
        version_number=version.version_number,
        node_count=node_count,
        new_nodes=stats["new"],
        changed_nodes=stats["changed"],
        unchanged_nodes=stats["unchanged"],
        removed_nodes=stats["removed"],
    )


@router.get("/{document_id}/versions", response_model=list[DocumentVersionOut])
def list_versions(document_id: int, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if doc is None:
        raise HTTPException(404, "Document not found")
    return (
        db.query(DocumentVersion)
        .filter(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.version_number)
        .all()
    )
