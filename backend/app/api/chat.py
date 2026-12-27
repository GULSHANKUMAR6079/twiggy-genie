"""Genie conversational chat API routes (REST + SSE streaming)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.agent.orchestrator import (
    PreparedAgentTurn,
    create_conversation,
    list_conversations,
    load_conversation_owned,
    prepare_agent_turn,
    public_preview_payload,
    run_agent_turn_prepared,
    stream_agent_turn_prepared,
)
from app.api.deps import get_current_user
from app.core.errors import AppError
from app.core.logging import get_logger, log_event
from app.db.session import get_db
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

router = APIRouter(prefix="/api/chat", tags=["chat"])
logger = get_logger("api.chat")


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
                preview=public_preview_payload(m.preview_json),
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
    def _prepare() -> PreparedAgentTurn:
        try:
            conv = load_conversation_owned(db, user, conversation_id)
            return prepare_agent_turn(db, user, conv, req.content)
        finally:
            # Release pooled DB connection immediately before multi-second LLM calls
            db.close()

    prepared = await asyncio.to_thread(_prepare)
    return await run_agent_turn_prepared(prepared)


@router.post("/conversations/{conversation_id}/messages/stream")
def stream_message(
    conversation_id: str,
    req: MessageSendRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EventSourceResponse:
    """Server-Sent Events streaming endpoint for Genie agent turns.

    Runs pre-stream ownership verification, live-cart read, and user-message
    persistence on the FastAPI worker threadpool using the already-authenticated
    `user` and request `db` session, then closes `db` immediately so zero DB
    connections or transactions remain open during the SSE stream.
    """
    try:
        conv = load_conversation_owned(db, user, conversation_id)
        prepared = prepare_agent_turn(db, user, conv, req.content)
    finally:
        # Release pooled DB connection BEFORE EventSourceResponse starts streaming
        db.close()

    async def event_generator():
        try:
            async for ev in stream_agent_turn_prepared(prepared):
                if await request.is_disconnected():
                    break
                yield {"event": ev["event"], "data": json.dumps(ev["data"], default=str)}
        except AppError as exc:
            yield {"event": "error", "data": json.dumps(exc.to_dict())}
        except Exception as exc:
            log_event(
                logger,
                "chat_stream_internal_error",
                user_id=user.id,
                conversation_id=conversation_id,
                error_type=type(exc).__name__,
            )
            yield {
                "event": "error",
                "data": json.dumps(
                    {
                        "error": {
                            "code": "STREAM_ERROR",
                            "message": "An unexpected streaming error occurred. Please retry.",
                        }
                    }
                ),
            }

    return EventSourceResponse(event_generator())
