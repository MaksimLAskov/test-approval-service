def create(client, headers, key="create-1", workspace="ws_1"):
    return client.post(
        f"/api/v1/workspaces/{workspace}/approval-requests",
        headers={**headers, "Idempotency-Key": key},
        json={
            "sourceType": "publication",
            "sourceId": "pub_123",
            "title": "Instagram reel draft",
            "description": "Needs final approval",
            "reviewerUserIds": ["usr_1", "usr_2"],
        },
    )


def test_health_and_ready(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}


def test_create_get_and_list(client, headers):
    response = create(client, headers)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"

    fetched = client.get(f"/api/v1/workspaces/ws_1/approval-requests/{body['id']}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == body["id"]

    listed = client.get("/api/v1/workspaces/ws_1/approval-requests", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1


def test_workspace_isolation(client, headers):
    created = create(client, headers).json()
    foreign_headers = {**headers, "X-Workspace-Id": "ws_2"}
    response = client.get(f"/api/v1/workspaces/ws_2/approval-requests/{created['id']}", headers=foreign_headers)
    assert response.status_code == 404


def test_path_and_auth_workspace_must_match(client, headers):
    response = client.get("/api/v1/workspaces/ws_2/approval-requests", headers=headers)
    assert response.status_code == 403


def test_idempotent_create_replays_same_response(client, headers):
    first = create(client, headers, key="same-key")
    second = create(client, headers, key="same-key")
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


def test_idempotency_key_payload_conflict(client, headers):
    assert create(client, headers, key="same-key").status_code == 201
    response = client.post(
        "/api/v1/workspaces/ws_1/approval-requests",
        headers={**headers, "Idempotency-Key": "same-key"},
        json={
            "sourceType": "publication",
            "sourceId": "another",
            "title": "Different",
            "reviewerUserIds": ["usr_1"],
        },
    )
    assert response.status_code == 409


def test_final_state_cannot_change(client, headers):
    request_id = create(client, headers).json()["id"]
    approved = client.post(
        f"/api/v1/workspaces/ws_1/approval-requests/{request_id}/approve",
        headers={**headers, "Idempotency-Key": "approve-1"},
        json={"comment": "Approved"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    rejected = client.post(
        f"/api/v1/workspaces/ws_1/approval-requests/{request_id}/reject",
        headers={**headers, "Idempotency-Key": "reject-1"},
        json={"reason": "Changed my mind"},
    )
    assert rejected.status_code == 409


def test_permissions_are_enforced(client, headers):
    read_only = {**headers, "X-Actions": "approval:read"}
    response = create(client, read_only)
    assert response.status_code == 403


def test_decision_is_idempotent(client, headers):
    request_id = create(client, headers).json()["id"]
    request_headers = {**headers, "Idempotency-Key": "decision-1"}
    first = client.post(
        f"/api/v1/workspaces/ws_1/approval-requests/{request_id}/reject",
        headers=request_headers,
        json={"reason": "Brand tone is wrong"},
    )
    second = client.post(
        f"/api/v1/workspaces/ws_1/approval-requests/{request_id}/reject",
        headers=request_headers,
        json={"reason": "Brand tone is wrong"},
    )
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()


def test_outbox_event_names_and_audit_trail(client, headers, db_session):
    from sqlalchemy import select
    from app.models.entities import AuditLog, OutboxEvent

    request_id = create(client, headers, key="audit-create").json()["id"]
    response = client.post(
        f"/api/v1/workspaces/ws_1/approval-requests/{request_id}/reject",
        headers={**headers, "Idempotency-Key": "audit-reject"},
        json={"reason": "Brand tone is wrong"},
    )
    assert response.status_code == 200

    audit_actions = db_session.scalars(
        select(AuditLog.action).where(AuditLog.request_id == request_id).order_by(AuditLog.created_at)
    ).all()
    event_types = db_session.scalars(
        select(OutboxEvent.event_type).where(OutboxEvent.aggregate_id == request_id).order_by(OutboxEvent.created_at)
    ).all()
    assert audit_actions == ["create", "reject"]
    assert event_types == ["approval_request.created", "approval_request.rejected"]


def test_validation_response_does_not_echo_invalid_input(client, headers):
    secret_like_value = "https://provider.example/signed?token=super-secret"
    response = client.post(
        "/api/v1/workspaces/ws_1/approval-requests",
        headers={**headers, "Idempotency-Key": "invalid-1"},
        json={
            "sourceType": "publication",
            "sourceId": "pub_1",
            "title": secret_like_value,
            "reviewerUserIds": [],
        },
    )
    assert response.status_code == 422
    assert secret_like_value not in response.text
    assert response.json()["error"] == "validation_error"
