"""End-to-end integration test covering full user journey, SSE chat streaming, and order tracking."""

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.agent.llm_provider import LLMProvider, LLMResponse, ToolCallSpec


class _SSEFlowProvider(LLMProvider):
    provider_name = "scripted_sse"
    model_name = "deterministic-sse"

    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, *, system_prompt, messages, tool_schemas) -> LLMResponse:  # type: ignore[override]
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(
                text="",
                tool_calls=[
                    ToolCallSpec(id="s1", name="search_restaurants", arguments={"city": "Bengaluru", "limit": 2}),
                    ToolCallSpec(id="s2", name="add_to_cart", arguments={"dish_id": "D0005", "quantity": 1}),
                    ToolCallSpec(id="s3", name="preview_order", arguments={}),
                ],
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=4.0,
            )
        return LLMResponse(
            text="I added Idli Sambar (₹286) from Chaat Hub 1. Would you like me to place this order?",
            provider=self.provider_name,
            model=self.model_name,
            latency_ms=3.0,
        )


def test_e2e_signup_sse_chat_preview_place_track_and_cancel(client: TestClient):
    # 1. Register user
    su = client.post(
        "/api/auth/signup",
        json={
            "email": "e2e_user@example.com",
            "password": "E2EStrongPassword!",
            "full_name": "E2E Diner",
            "diet": "veg",
            "allergens": ["peanuts"],
            "city": "Bengaluru",
            "budget": 400,
        },
    )
    assert su.status_code == 201
    tok = su.json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    # 2. Create conversation
    conv = client.post("/api/chat/conversations", headers=headers, json={"title": "Lunch"})
    assert conv.status_code == 201
    conv_id = conv.json()["id"]

    # 3. Stream message via SSE and verify real tool_start, tool_end, cart_update, preview, token, done events
    with patch("app.agent.orchestrator.get_llm_provider", return_value=_SSEFlowProvider()):
        with client.stream(
            "POST",
            f"/api/chat/conversations/{conv_id}/messages/stream",
            headers=headers,
            json={"content": "Order veg lunch under 300 with no peanuts"},
        ) as resp:
            assert resp.status_code == 200
            raw_sse = "".join(resp.iter_text())

    for expected_event in ("event: meta", "event: tool_start", "event: tool_end", "event: cart_update", "event: preview", "event: token", "event: done"):
        assert expected_event in raw_sse, f"Missing {expected_event} in SSE stream"

    # 4. Verify persisted conversation has tool_traces and preview confirmation_id
    detail = client.get(f"/api/chat/conversations/{conv_id}", headers=headers).json()
    assert len(detail["messages"]) == 2
    assistant_msg = detail["messages"][1]
    assert len(assistant_msg["tool_traces"]) == 3
    cid = assistant_msg["preview"]["confirmation_id"]
    assert cid.startswith("cnf_")

    # 5. Explicitly place order using preview confirmation_id
    placed = client.post("/api/orders/place", headers=headers, json={"confirmation_id": cid})
    assert placed.status_code == 201
    order_id = placed.json()["id"]

    # 6. Track order and verify cart was cleared
    track = client.get(f"/api/orders/{order_id}/track", headers=headers)
    assert track.status_code == 200
    assert track.json()["current_status"] == "PLACED"
    assert client.get("/api/cart", headers=headers).json()["items"] == []

    # 7. Cancel order while still in PLACED state
    cancel = client.post(f"/api/orders/{order_id}/cancel", headers=headers, json={"reason": "E2E test"})
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "CANCELLED"
