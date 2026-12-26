"""LLM provider endpoints (CRUD, connection testing, model listing)."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db
from app.schemas.providers import (
    ModelListOut,
    ProviderCreateRequest,
    ProviderListOut,
    ProviderOut,
    ProviderTestUnsavedRequest,
    ProviderUpdateRequest,
    TestConnectionOut,
)
from app.services.providers import (
    create_provider,
    delete_provider,
    get_visible_provider,
    list_provider_models,
    list_visible_providers,
    test_saved_provider,
    test_unsaved_provider,
    to_provider_out,
    update_provider,
)

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("", response_model=ProviderListOut)
async def list_providers(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> ProviderListOut:
    items, total = await list_visible_providers(db, user=current_user, limit=limit, offset=offset)
    return ProviderListOut(
        items=[to_provider_out(p) for p in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ProviderOut, status_code=status.HTTP_201_CREATED)
async def create_provider_endpoint(
    payload: ProviderCreateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> ProviderOut:
    provider = await create_provider(db, payload=payload, user=current_user, settings=settings)
    return to_provider_out(provider)


@router.post("/test", response_model=TestConnectionOut)
async def test_unsaved_provider_endpoint(
    payload: ProviderTestUnsavedRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> TestConnectionOut:
    return await test_unsaved_provider(
        db,
        provider_type=payload.type,
        base_url=payload.base_url,
        api_key=payload.api_key,
        extra_config=payload.extra_config,
        user=current_user,
        settings=settings,
    )


@router.get("/{provider_id}", response_model=ProviderOut)
async def get_provider(
    provider_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> ProviderOut:
    provider = await get_visible_provider(db, provider_id=provider_id, user=current_user)
    return to_provider_out(provider)


@router.patch("/{provider_id}", response_model=ProviderOut)
async def update_provider_endpoint(
    provider_id: uuid.UUID,
    payload: ProviderUpdateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> ProviderOut:
    provider = await update_provider(
        db,
        provider_id=provider_id,
        payload=payload,
        user=current_user,
        settings=settings,
    )
    return to_provider_out(provider)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider_endpoint(
    provider_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    await delete_provider(db, provider_id=provider_id, user=current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{provider_id}/test", response_model=TestConnectionOut)
async def test_provider_endpoint(
    provider_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> TestConnectionOut:
    return await test_saved_provider(
        db,
        provider_id=provider_id,
        user=current_user,
        settings=settings,
    )


@router.get("/{provider_id}/models", response_model=ModelListOut)
async def list_models_endpoint(
    provider_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> ModelListOut:
    models, cached = await list_provider_models(
        db,
        provider_id=provider_id,
        user=current_user,
        settings=settings,
    )
    return ModelListOut(models=models, cached=cached)
