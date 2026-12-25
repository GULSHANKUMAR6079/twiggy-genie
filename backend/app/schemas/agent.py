"""Pydantic schemas for Genie conversations, messages, tool traces, and SSE payloads."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolTraceEvent(BaseModel):
    step_id: str
    tool_name: str
    label: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: Literal["pending", "success", "error"]
    duration_ms: float | None = None
    summary: str | None = None
    error_code: str | None = None


class TokenUsageOut(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class ConversationCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class MessageSendRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class ConversationMessageOut(BaseModel):
    id: str
    role: Literal["user", "assistant", "tool"]
    content: str
    tool_traces: list[ToolTraceEvent] = Field(default_factory=list)
    preview: dict[str, Any] | None = None
    created_at: datetime


class ConversationSummaryOut(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ConversationDetailOut(BaseModel):
    id: str
    title: str
    state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    messages: list[ConversationMessageOut] = Field(default_factory=list)


class AgentTurnResultOut(BaseModel):
    conversation_id: str
    assistant_message: ConversationMessageOut
    tool_traces: list[ToolTraceEvent] = Field(default_factory=list)
    cart: dict[str, Any] | None = None
    preview: dict[str, Any] | None = None
    order: dict[str, Any] | None = None
    provider: str
    model: str
    llm_latency_ms: float
    tool_latency_ms: float
    total_latency_ms: float
    usage: TokenUsageOut | None = None
