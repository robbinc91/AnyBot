"""File upload, listing, metadata, isolated streaming download, and delete endpoints."""

import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db
from app.schemas.files import FileOut
from app.services.files import (
    delete_file,
    get_owned_file,
    list_files,
    read_file_bytes,
    upload_file,
)

router = APIRouter(prefix="/files", tags=["files"])

_SAFE_INLINE_MIMES = frozenset({"image/png", "image/jpeg", "image/webp"})


@router.post("", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload_file_endpoint(
    file: UploadFile = File(...),  # noqa: B008
    conversation_id: uuid.UUID | None = Form(default=None),  # noqa: B008
    bot_id: uuid.UUID | None = Form(default=None),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> FileOut:
    record = await upload_file(
        db,
        upload=file,
        user=current_user,
        settings=settings,
        conversation_id=conversation_id,
        bot_id=bot_id,
    )
    return FileOut.model_validate(record)


@router.get("", response_model=list[FileOut])
async def list_files_endpoint(
    conversation_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[FileOut]:
    files = await list_files(
        db,
        user=current_user,
        conversation_id=conversation_id,
        limit=limit,
        offset=offset,
    )
    return [FileOut.model_validate(f) for f in files]


@router.get("/{file_id}", response_model=FileOut)
async def get_file_endpoint(
    file_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> FileOut:
    record = await get_owned_file(db, file_id=file_id, user=current_user)
    return FileOut.model_validate(record)


@router.get("/{file_id}/content")
async def get_file_content_endpoint(
    file_id: uuid.UUID,
    download: bool = Query(default=False),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> Response:
    record = await get_owned_file(db, file_id=file_id, user=current_user)
    data = read_file_bytes(record, settings)
    disposition = (
        "inline"
        if (not download and record.kind == "image" and record.mime_type in _SAFE_INLINE_MIMES)
        else "attachment"
    )
    safe_filename = record.sanitized_name.replace('"', "")
    headers = {
        "Content-Disposition": f'{disposition}; filename="{safe_filename}"',
        "X-Content-Type-Options": "nosniff",
    }
    return Response(content=data, media_type=record.mime_type, headers=headers)


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file_endpoint(
    file_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> Response:
    await delete_file(db, file_id=file_id, user=current_user, settings=settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
