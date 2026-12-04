# Pydantic request/response schemas for the review workflow API.
import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class ProposalCreate(BaseModel):
    proposal_type: str = Field(..., description="create (新标签) / rename (改名) / merge (合并)")
    source: str = Field(..., description="user / ai")
    content: dict | None = None
    evidence: str | None = Field(
        None, description="mandatory for source='ai'; optional for source='user'"
    )


class RejectRequest(BaseModel):
    reason: str = Field(..., min_length=1, description="mandatory rejection reason")


class ProposalOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    proposal_type: str
    source: str
    evidence: str | None
    status: str
    reason: str | None
    content: dict | None
    created_by: uuid.UUID
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    target_tag_id: uuid.UUID | None
    merge_into_tag_id: uuid.UUID | None
