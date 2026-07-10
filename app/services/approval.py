import hashlib
import json
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.entities import ApprovalRequest, ApprovalStatus, AuditLog, IdempotencyRecord, OutboxEvent
from app.schemas.approval import ApprovalResponse, CreateApprovalRequest


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def serialize(entity: ApprovalRequest) -> dict:
    return ApprovalResponse(
        id=entity.id,
        workspaceId=entity.workspace_id,
        sourceType=entity.source_type,
        sourceId=entity.source_id,
        title=entity.title,
        description=entity.description,
        reviewerUserIds=entity.reviewer_user_ids,
        status=entity.status,
        decisionComment=entity.decision_comment,
        decisionReason=entity.decision_reason,
        createdBy=entity.created_by,
        decidedBy=entity.decided_by,
        createdAt=entity.created_at,
        updatedAt=entity.updated_at,
        decidedAt=entity.decided_at,
    ).model_dump(mode="json")


def hash_payload(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def replay_or_conflict(db: Session, workspace_id: str, key: str, operation: str, payload_hash: str) -> dict | None:
    record = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.workspace_id == workspace_id,
            IdempotencyRecord.idempotency_key == key,
            IdempotencyRecord.operation == operation,
        )
    )
    if not record:
        return None
    if record.request_hash != payload_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "idempotency_conflict", "message": "Idempotency-Key was reused with another payload"},
        )
    return record.response_body


def record_change(
    db: Session,
    request: ApprovalRequest,
    actor_user_id: str,
    action: str,
    from_status: str | None,
    metadata: dict,
) -> None:
    safe_metadata = {k: v for k, v in metadata.items() if k in {"comment", "reason"}}
    db.add(
        AuditLog(
            workspace_id=request.workspace_id,
            request_id=request.id,
            actor_user_id=actor_user_id,
            action=action,
            from_status=from_status,
            to_status=request.status.value,
            metadata_json=safe_metadata,
        )
    )
    db.add(
        OutboxEvent(
            workspace_id=request.workspace_id,
            aggregate_type="approval_request",
            aggregate_id=request.id,
            event_type={
                "create": "approval_request.created",
                "approve": "approval_request.approved",
                "reject": "approval_request.rejected",
                "cancel": "approval_request.cancelled",
            }[action],
            payload={
                "eventVersion": 1,
                "requestId": request.id,
                "workspaceId": request.workspace_id,
                "sourceType": request.source_type.value,
                "sourceId": request.source_id,
                "status": request.status.value,
                "actorUserId": actor_user_id,
                "occurredAt": utcnow().isoformat(),
            },
        )
    )


def create_request(db: Session, workspace_id: str, actor: str, body: CreateApprovalRequest, key: str) -> dict:
    operation = "create"
    payload = body.model_dump(mode="json")
    request_hash = hash_payload(payload)
    replay = replay_or_conflict(db, workspace_id, key, operation, request_hash)
    if replay is not None:
        return replay

    entity = ApprovalRequest(
        workspace_id=workspace_id,
        source_type=body.sourceType,
        source_id=body.sourceId,
        title=body.title,
        description=body.description,
        reviewer_user_ids=body.reviewerUserIds,
        created_by=actor,
    )
    db.add(entity)
    db.flush()
    record_change(db, entity, actor, "create", None, {})
    response = serialize(entity)
    db.add(
        IdempotencyRecord(
            workspace_id=workspace_id,
            idempotency_key=key,
            operation=operation,
            request_hash=request_hash,
            response_status=201,
            response_body=response,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        replay = replay_or_conflict(db, workspace_id, key, operation, request_hash)
        if replay is not None:
            return replay
        raise
    return response


def get_request_or_404(db: Session, workspace_id: str, request_id: str) -> ApprovalRequest:
    entity = db.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.id == request_id,
            ApprovalRequest.workspace_id == workspace_id,
        )
    )
    if not entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "Approval request was not found"},
        )
    return entity


def list_requests(db: Session, workspace_id: str, limit: int, offset: int, approval_status: ApprovalStatus | None):
    filters = [ApprovalRequest.workspace_id == workspace_id]
    if approval_status:
        filters.append(ApprovalRequest.status == approval_status)
    total = db.scalar(select(func.count()).select_from(ApprovalRequest).where(*filters)) or 0
    items = db.scalars(
        select(ApprovalRequest)
        .where(*filters)
        .order_by(ApprovalRequest.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [serialize(item) for item in items], total


def decide(
    db: Session,
    workspace_id: str,
    request_id: str,
    actor: str,
    action: str,
    key: str,
    payload: dict,
) -> dict:
    operation = f"{action}:{request_id}"
    request_hash = hash_payload(payload)
    replay = replay_or_conflict(db, workspace_id, key, operation, request_hash)
    if replay is not None:
        return replay

    entity = db.scalar(
        select(ApprovalRequest)
        .where(ApprovalRequest.id == request_id, ApprovalRequest.workspace_id == workspace_id)
        .with_for_update()
    )
    if not entity:
        raise HTTPException(status_code=404, detail={"error": "not_found", "message": "Approval request was not found"})

    # The row lock may have waited for another transaction using the same key.
    # Re-check idempotency after acquiring it so a concurrent retry is replayed
    # instead of being rejected only because the first request finalized the aggregate.
    replay = replay_or_conflict(db, workspace_id, key, operation, request_hash)
    if replay is not None:
        return replay

    if entity.status != ApprovalStatus.pending:
        raise HTTPException(
            status_code=409,
            detail={"error": "conflict", "message": f"Request is already in final state: {entity.status.value}"},
        )

    previous = entity.status.value
    entity.status = {
        "approve": ApprovalStatus.approved,
        "reject": ApprovalStatus.rejected,
        "cancel": ApprovalStatus.cancelled,
    }[action]
    entity.decided_by = actor
    entity.decided_at = utcnow()
    entity.updated_at = entity.decided_at
    entity.decision_comment = payload.get("comment") if action == "approve" else None
    entity.decision_reason = payload.get("reason") if action in {"reject", "cancel"} else None
    record_change(db, entity, actor, action, previous, payload)
    response = serialize(entity)
    db.add(
        IdempotencyRecord(
            workspace_id=workspace_id,
            idempotency_key=key,
            operation=operation,
            request_hash=request_hash,
            response_status=200,
            response_body=response,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        replay = replay_or_conflict(db, workspace_id, key, operation, request_hash)
        if replay is not None:
            return replay
        raise
    return response
