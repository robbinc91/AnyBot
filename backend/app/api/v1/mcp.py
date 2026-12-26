"""MCP Servers & Tools REST API (AC-11.1–11.4). Bare JSON arrays on list endpoints."""

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db
from app.schemas.mcp import (
    McpServerCreateRequest,
    McpServerOut,
    McpServerUpdateRequest,
    McpToolOut,
)
from app.services.mcp import (
    create_server,
    delete_server,
    get_visible_server,
    list_server_tools_out,
    list_visible_servers,
    refresh_server,
    to_mcp_server_out,
    update_server,
)

router = APIRouter(prefix="/mcp", tags=["mcp"])


@router.get("/servers", response_model=list[McpServerOut])
async def list_mcp_servers_endpoint(
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[McpServerOut]:
    servers = await list_visible_servers(db, user=user)
    return [to_mcp_server_out(s) for s in servers]


@router.post("/servers", response_model=McpServerOut, status_code=status.HTTP_201_CREATED)
async def create_mcp_server_endpoint(
    payload: McpServerCreateRequest,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> McpServerOut:
    server = await create_server(db, payload=payload, user=user, settings=settings)
    return to_mcp_server_out(server)


@router.get("/servers/{server_id}", response_model=McpServerOut)
async def get_mcp_server_endpoint(
    server_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> McpServerOut:
    server = await get_visible_server(db, server_id=server_id, user=user)
    return to_mcp_server_out(server)


@router.patch("/servers/{server_id}", response_model=McpServerOut)
async def update_mcp_server_endpoint(
    server_id: uuid.UUID,
    payload: McpServerUpdateRequest,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> McpServerOut:
    server = await update_server(
        db, server_id=server_id, payload=payload, user=user, settings=settings
    )
    return to_mcp_server_out(server)


@router.delete("/servers/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mcp_server_endpoint(
    server_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    await delete_server(db, server_id=server_id, user=user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/servers/{server_id}/refresh", response_model=McpServerOut)
async def refresh_mcp_server_endpoint(
    server_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> McpServerOut:
    server = await refresh_server(db, server_id=server_id, user=user, settings=settings)
    return to_mcp_server_out(server)


@router.get("/servers/{server_id}/tools", response_model=list[McpToolOut])
async def list_mcp_server_tools_endpoint(
    server_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[McpToolOut]:
    server = await get_visible_server(db, server_id=server_id, user=user)
    return list_server_tools_out(server)
