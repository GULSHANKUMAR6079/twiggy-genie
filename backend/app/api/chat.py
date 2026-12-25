"""Genie conversational chat API routes (REST + SSE streaming)."""

from __future__ import annotations

import json
from datetime import UTC

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.agent.orchestrator import (
    create_conversation,
    list_conversations,
    load_conversation_owned,
    run_agent_turn,
    stream_agent_turn,
)
from app.api.deps import get_current_user
from app.core.errors import AppError
from app.db.session import SessionLocal, get_db
from app.models.entities import User
from app.schemas.agent import (
    AgentTurnResultOut,
    ConversationCreateRequest,
    ConversationDetailOut,
    ConversationMessageOut,
    ConversationSummaryOut,
    MessageSendRequest,
    ToolTraceEvent,
)
from app.services.auth_service import load_user_full

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.get("/conversations", response_model=list[ConversationSummaryOut])
def get_conversations(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConversationSummaryOut]:
    convs = list_conversations(db, user)
    return [
        ConversationSummaryOut(
            id=c.id,
            title=c.title,
            created_at=c.created_at,
            updated_at=c.updated_at,
            message_count=len(c.messages),
        )
        for c in convs
    ]


@router.post("/conversations", response_model=ConversationDetailOut, status_code=status.HTTP_201_CREATED)
def post_conversation(
    req: ConversationCreateRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    conv = create_conversation(db, user, title=req.title if req else None)
    return ConversationDetailOut(
        id=conv.id,
        title=conv.title,
        state=conv.state_json or {},
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[],
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    conv = load_conversation_owned(db, user, conversation_id)
    return ConversationDetailOut(
        id=conv.id,
        title=conv.title,
        state=conv.state_json or {},
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[
            ConversationMessageOut(
                id=m.id,
                role=m.role,  # type: ignore[arg-type]
                content=m.content,
                tool_traces=[ToolTraceEvent.model_validate(t) for t in (m.tool_traces_json or [])],
                preview=m.preview_json,
                created_at=m.created_at,
            )
            for m in sorted(
                conv.messages,
                key=lambda x: x.created_at.replace(tzinfo=UTC) if x.created_at.tzinfo is None else x.created_at.astimezone(UTC),
            )
        ],
    )


@router.post("/conversations/{conversation_id}/messages", response_model=AgentTurnResultOut)
async def send_message(
    conversation_id: str,
    req: MessageSendRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentTurnResultOut:
    conv = load_conversation_owned(db, user, conversation_id)
    return await run_agent_turn(db, user, conv, req.content)


@router.post("/conversations/{conversation_id}/messages/stream")
async def stream_message(
    conversation_id: str,
    req: MessageSendRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> EventSourceResponse:
    """Server-Sent Events streaming endpoint for Genie agent turns."""
    user_id = user.id
    content = req.content

    # Validate ownership up front so 403/404 returns proper HTTP status before streaming starts
    with SessionLocal() as check_db:
        fresh_u = load_user_full(check_db, user_id)
        load_conversation_owned(check_db, fresh_u, conversation_id)

    async def event_generator():
        with SessionLocal() as db:
            fresh_user = load_user_full(db, user_id)
            conv = load_conversation_owned(db, fresh_user, conversation_id)
            try:
                async for ev in stream_agent_turn(db, fresh_user, conv, content):
                    if await request.is_disconnected():
                        break
                    yield {"event": ev["event"], "data": json.dumps(ev["data"], default=str)}
            except AppError as exc:
                yield {"event": "error", "data": json.dumps(exc.to_dict())}
            except Exception as exc:
                yield {
                    "event": "error",
                    "data": json.dumps({"error": {"code": "STREAM_ERROR", "message": str(exc)}}),
                }

    return EventSourceResponse(event_generator())
