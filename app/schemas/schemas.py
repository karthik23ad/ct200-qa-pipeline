from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class NodeOut(BaseModel):
    id: int
    logical_id: str
    heading: str
    level: int
    body_text: str
    content_hash: str
    parent_id: Optional[int]
    order_index: int
    path: str
    is_table: bool

    class Config:
        from_attributes = True


class NodeWithChildren(NodeOut):
    children: list["NodeOut"] = []


class DocumentVersionOut(BaseModel):
    id: int
    document_id: int
    version_number: int
    source_filename: str
    created_at: datetime

    class Config:
        from_attributes = True


class IngestResponse(BaseModel):
    document_id: int
    version_id: int
    version_number: int
    node_count: int
    new_nodes: int = 0
    changed_nodes: int = 0
    unchanged_nodes: int = 0
    removed_nodes: int = 0


class DiffResponse(BaseModel):
    logical_id: str
    changed: bool
    old_version: Optional[int]
    new_version: Optional[int]
    old_heading: Optional[str] = None
    new_heading: Optional[str] = None
    old_hash: Optional[str] = None
    new_hash: Optional[str] = None
    summary: str


class SelectionCreate(BaseModel):
    name: str
    node_ids: list[int] = Field(..., min_length=1)


class SelectionOut(BaseModel):
    id: int
    name: str
    created_at: datetime
    node_ids: list[int]

    class Config:
        from_attributes = True


class TestCase(BaseModel):
    id: str
    description: str
    steps: list[str]
    expected_result: str
    source_node_id: int


class GenerateRequest(BaseModel):
    force_new: bool = False  # if True, create a new generation even if one exists for this selection


class GenerationOut(BaseModel):
    id: str
    selection_id: int
    created_at: str
    status: str  # "success" | "generation_failed"
    test_cases: list[TestCase] = []
    source_node_hashes: dict[str, str] = {}
    error_detail: Optional[str] = None


class StalenessNodeStatus(BaseModel):
    node_id: int
    logical_id: str
    heading_at_generation: str
    hash_at_generation: str
    current_hash: Optional[str]
    status: str  # "fresh" | "stale" | "deleted"


class StalenessResponse(BaseModel):
    generation_id: str
    overall_status: str  # "fresh" | "stale"
    nodes: list[StalenessNodeStatus]
