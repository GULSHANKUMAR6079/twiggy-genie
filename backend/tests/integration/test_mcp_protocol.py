"""Live MCP protocol tests using the official MCP Python SDK Streamable HTTP client.

Starts a real uvicorn ASGI server on an ephemeral localhost port and connects via
`mcp.client.streamable_http.streamable_http_client` + `mcp.ClientSession` —
zero mocked MCP protocol calls.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Generator

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

EXPECTED_EIGHT_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_server_url(seeded_db_url: str) -> Generator[str, None, None]:
    from app.main import create_app

    port = _free_port()
    app = create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=0.5)
            if r.status_code == 200:
                break
        except Exception:
            pass
        time.sleep(0.1)
    else:
        raise RuntimeError("Live test server failed to start")

    yield base_url
    server.should_exit = True
    thread.join(timeout=5.0)


@pytest.mark.asyncio
async def test_mcp_streamable_http_full_lifecycle_and_isolation(live_server_url: str):
    # 1. Obtain two isolated eval tokens over HTTP
    async with httpx.AsyncClient(base_url=live_server_url) as hc:
        # Unauthenticated /mcp must fail 401
        unauth = await hc.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert unauth.status_code == 401

        r1 = await hc.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500},
        )
        assert r1.status_code == 201
        token_a = r1.json()["token"]

        r2 = await hc.post(
            "/api/eval/token",
            json={"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000},
        )
        assert r2.status_code == 201
        token_b = r2.json()["token"]

    # 2. Connect User A using official MCP Streamable HTTP client
    mcp_url = f"{live_server_url}/mcp"
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token_a}"}) as mcp_http_a:
        async with streamable_http_client(mcp_url, http_client=mcp_http_a) as (read_s, write_s, _get_sid):
            async with ClientSession(read_s, write_s) as session:
                init_res = await session.initialize()
                assert init_res.serverInfo.name == "Twiggy Genie MCP Server"

                # Verify EXACTLY the 8 required tools
                tools_res = await session.list_tools()
                tool_names = {t.name for t in tools_res.tools}
                assert tool_names == EXPECTED_EIGHT_TOOLS

                # Tool 1: search_restaurants
                sr = await session.call_tool("search_restaurants", {"city": "Bengaluru", "limit": 5})
                assert not sr.isError
                sr_data = sr.structuredContent or json.loads(sr.content[0].text)
                assert sr_data["total_found"] > 0

                # Tool 2: get_menu on R001
                gm = await session.call_tool("get_menu", {"restaurant_id": "R001"})
                assert not gm.isError
                gm_data = gm.structuredContent or json.loads(gm.content[0].text)
                assert gm_data["menu"]["restaurant"]["id"] == "R001"
                assert gm_data["menu"]["total_dishes"] == 25

                # Policy check via MCP: peanut dish D0010 MUST fail
                bad_add = await session.call_tool("add_to_cart", {"dish_id": "D0010", "quantity": 1})
                assert bad_add.isError
                assert "ALLERGEN_VIOLATION" in bad_add.content[0].text

                # Tool 3: add_to_cart with D0001 (veg, no peanuts)
                add = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
                assert not add.isError
                add_data = add.structuredContent or json.loads(add.content[0].text)
                assert add_data["item_count"] == 1

                # Tool 4: view_cart
                vc = await session.call_tool("view_cart", {})
                assert not vc.isError
                vc_data = vc.structuredContent or json.loads(vc.content[0].text)
                assert vc_data["items"][0]["dish_id"] == "D0001"

                # Tool 5: preview_order
                pv = await session.call_tool("preview_order", {})
                assert not pv.isError
                pv_data = pv.structuredContent or json.loads(pv.content[0].text)
                confirmation_id = pv_data["confirmation_id"]
                assert confirmation_id.startswith("cnf_")

                # Tool 6: place_order
                po = await session.call_tool("place_order", {"confirmation_id": confirmation_id})
                assert not po.isError
                po_data = po.structuredContent or json.loads(po.content[0].text)
                order_id = po_data["id"]
                assert po_data["status"] == "PLACED"

                # Replay via MCP MUST fail
                replay = await session.call_tool("place_order", {"confirmation_id": confirmation_id})
                assert replay.isError
                assert "CONFIRMATION_ALREADY_USED" in replay.content[0].text

                # Tool 7: track_order
                tr = await session.call_tool("track_order", {"order_id": order_id})
                assert not tr.isError
                tr_data = tr.structuredContent or json.loads(tr.content[0].text)
                assert tr_data["order_id"] == order_id

                # Tool 8: cancel_order
                cn = await session.call_tool("cancel_order", {"order_id": order_id, "reason": "MCP test cancel"})
                assert not cn.isError
                cn_data = cn.structuredContent or json.loads(cn.content[0].text)
                assert cn_data["status"] == "CANCELLED"

    # 3. Verify User B over MCP cannot see User A's cart or order
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token_b}"}) as mcp_http_b:
        async with streamable_http_client(mcp_url, http_client=mcp_http_b) as (read_s, write_s, _get_sid):
            async with ClientSession(read_s, write_s) as session_b:
                await session_b.initialize()
                vc_b = await session_b.call_tool("view_cart", {})
                vc_b_data = vc_b.structuredContent or json.loads(vc_b.content[0].text)
                assert vc_b_data["items"] == []

                tr_b = await session_b.call_tool("track_order", {"order_id": order_id})
                assert tr_b.isError
                assert "ORDER_OWNERSHIP_VIOLATION" in tr_b.content[0].text
