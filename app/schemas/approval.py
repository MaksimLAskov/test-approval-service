from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.entities import ApprovalStatus, SourceType


class CreateApprovalRequest(BaseModel):
    sourceType: SourceType
    sourceId: str = Field(min_length=1, max_length=255)
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    reviewerUserIds: list[str] = Field(min_length=1, max_length=100)

    @field_validator("reviewerUserIds")
    @classmethod
    def validate_reviewers(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("reviewerUserIds must not contain blank identifiers")
        if len(set(value)) != len(value):
            raise ValueError("reviewerUserIds must be unique")
        return value


class ApproveRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=5000)


class RejectRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=5000)


class CancelRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=5000)


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workspaceId: str
    sourceType: SourceType
    sourceId: str
    title: str
    description: str | None
    reviewerUserIds: list[str]
    status: ApprovalStatus
    decisionComment: str | None
    decisionReason: str | None
    createdBy: str
    decidedBy: str | None
    createdAt: datetime
    updatedAt: datetime
    decidedAt: datetime | None


class ApprovalListResponse(BaseModel):
    items: list[ApprovalResponse]
    limit: int
    offset: int
    total: int


class ErrorResponse(BaseModel):
    error: Literal["forbidden", "not_found", "conflict", "validation_error", "idempotency_conflict"]
    message: str
