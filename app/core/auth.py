from dataclasses import dataclass

from fastapi import Header, HTTPException, status


@dataclass(frozen=True)
class AuthContext:
    workspace_id: str
    user_id: str
    actions: frozenset[str]


def get_auth_context(
    x_workspace_id: str = Header(alias="X-Workspace-Id"),
    x_user_id: str = Header(alias="X-User-Id"),
    x_actions: str = Header(alias="X-Actions"),
) -> AuthContext:
    actions = frozenset(item.strip() for item in x_actions.split(",") if item.strip())
    return AuthContext(workspace_id=x_workspace_id, user_id=x_user_id, actions=actions)


def require_action(ctx: AuthContext, action: str) -> None:
    if action not in ctx.actions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "forbidden", "message": f"Missing action: {action}"},
        )
