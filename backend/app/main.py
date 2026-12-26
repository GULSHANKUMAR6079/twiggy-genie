"""FastAPI application entrypoint mounting REST Commerce API and Remote MCP Server."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.routing import Route

from app.agent.llm_provider import (
    close_llm_providers,
    validate_runtime_llm_config,
    warmup_llm_provider,
)
from app.api import auth, cart, chat, health, orders, restaurants
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger, log_event, request_id_ctx, user_id_ctx
from app.mcp.server import create_mcp_server

configure_logging()
logger = get_logger("main")


def create_app() -> FastAPI:
    settings = get_settings()
    mcp_server, mcp_asgi_app = create_mcp_server()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        validate_runtime_llm_config(settings)
        await warmup_llm_provider()
        log_event(logger, "server_starting")
        try:
            async with mcp_server.session_manager.run():
                yield
        finally:
            await close_llm_providers()
            log_event(logger, "server_stopped")

    app = FastAPI(
        title="Twiggy Genie API & MCP Server",
        version="1.0.0",
        description="Production-grade AI food-ordering commerce backend and Streamable HTTP MCP server.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list + ["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id", "X-Request-Id"],
    )

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        tok_req = request_id_ctx.set(req_id)
        tok_usr = user_id_ctx.set("-")
        try:
            response = await call_next(request)
            response.headers["X-Request-Id"] = req_id
            return response
        finally:
            request_id_ctx.reset(tok_req)
            user_id_ctx.reset(tok_usr)

    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_dict())

    # REST API routers
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(restaurants.router)
    app.include_router(cart.router)
    app.include_router(orders.router)
    app.include_router(chat.router)

    # Mount Remote Streamable HTTP MCP Server directly on /mcp and /mcp/ (no 307 redirects!)
    app.router.routes.append(
        Route("/mcp", endpoint=mcp_asgi_app, methods=["GET", "POST", "DELETE", "OPTIONS"])
    )
    app.router.routes.append(
        Route("/mcp/", endpoint=mcp_asgi_app, methods=["GET", "POST", "DELETE", "OPTIONS"])
    )

    return app


app = create_app()
