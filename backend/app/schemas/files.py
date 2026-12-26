"""Pydantic schemas for uploaded and tool-generated files."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

FileKind = Literal["image", "document", "generated"]
FileSource = Literal["upload", "tool"]


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    conversation_id: uuid.UUID | None
    message_id: uuid.UUID | None
    bot_id: uuid.UUID | None
    original_name: str
    sanitized_name: str
    storage_path: str
    mime_type: str
    size_bytes: int
    kind: FileKind
    source: FileSource
    extracted_text: str | None
    sha256: str
    created_at: datetime
