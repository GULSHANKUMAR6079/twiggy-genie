"""Context propagation for authenticated MCP user identity.

User identity is NEVER accepted from LLM tool arguments. Instead, the ASGI
bearer-auth middleware verifies the Authorization header against the database
and binds the authenticated user_id into a ContextVar for the duration of the
MCP request.
"""

from __future__ import annotations

from contextvars import ContextVar

from app.core.errors import AuthError

current_mcp_user_id: ContextVar[str | None] = ContextVar("current_mcp_user_id", default=None)


def require_mcp_user_id() -> str:
    uid = current_mcp_user_id.get()
    if not uid:
        raise AuthError(code="UNAUTHORIZED", message="Authenticated MCP user context is missing.")
    return uid
