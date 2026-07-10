from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.auth import AuthContext, get_auth_context, require_action
from app.db.session import get_db
from app.models.entities import ApprovalStatus
from app.schemas.approval import (
    ApprovalListResponse,
    ApprovalResponse,
    ApproveRequest,
    CancelRequest,
    CreateApprovalRequest,
    RejectRequest,
)
from app.services.approval import create_request, decide, get_request_or_404, list_requests, serialize

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/ready")
def ready(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ready"}


@router.post(
    "/api/v1/workspaces/{workspace_id}/approval-requests",
    response_model=ApprovalResponse,
    status_code=201,
)
def create_approval_request(
    workspace_id: str,
    body: CreateApprovalRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=255),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    require_action(ctx, "approval:create")
    if ctx.workspace_id != workspace_id:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail={"error": "forbidden", "message": "Workspace mismatch"})
    return create_request(db, workspace_id, ctx.user_id, body, idempotency_key)


@router.get(
    "/api/v1/workspaces/{workspace_id}/approval-requests",
    response_model=ApprovalListResponse,
)
def get_approval_requests(
    workspace_id: str,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    status: ApprovalStatus | None = Query(default=None),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    require_action(ctx, "approval:read")
    if ctx.workspace_id != workspace_id:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail={"error": "forbidden", "message": "Workspace mismatch"})
    items, total = list_requests(db, workspace_id, limit, offset, status)
    return {"items": items, "limit": limit, "offset": offset, "total": total}


@router.get(
    "/api/v1/workspaces/{workspace_id}/approval-requests/{request_id}",
    response_model=ApprovalResponse,
)
def get_approval_request(
    workspace_id: str,
    request_id: str,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    require_action(ctx, "approval:read")
    if ctx.workspace_id != workspace_id:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail={"error": "forbidden", "message": "Workspace mismatch"})
    return serialize(get_request_or_404(db, workspace_id, request_id))


def _check_workspace(ctx: AuthContext, workspace_id: str):
    if ctx.workspace_id != workspace_id:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail={"error": "forbidden", "message": "Workspace mismatch"})


@router.post("/api/v1/workspaces/{workspace_id}/approval-requests/{request_id}/approve", response_model=ApprovalResponse)
def approve(
    workspace_id: str,
    request_id: str,
    body: ApproveRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=255),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    require_action(ctx, "approval:decide")
    _check_workspace(ctx, workspace_id)
    return decide(db, workspace_id, request_id, ctx.user_id, "approve", idempotency_key, body.model_dump())


@router.post("/api/v1/workspaces/{workspace_id}/approval-requests/{request_id}/reject", response_model=ApprovalResponse)
def reject(
    workspace_id: str,
    request_id: str,
    body: RejectRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=255),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    require_action(ctx, "approval:decide")
    _check_workspace(ctx, workspace_id)
    return decide(db, workspace_id, request_id, ctx.user_id, "reject", idempotency_key, body.model_dump())


@router.post("/api/v1/workspaces/{workspace_id}/approval-requests/{request_id}/cancel", response_model=ApprovalResponse)
def cancel(
    workspace_id: str,
    request_id: str,
    body: CancelRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=255),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    require_action(ctx, "approval:cancel")
    _check_workspace(ctx, workspace_id)
    return decide(db, workspace_id, request_id, ctx.user_id, "cancel", idempotency_key, body.model_dump())
