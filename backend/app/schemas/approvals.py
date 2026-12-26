"""Pydantic schemas for tool approvals (AC-8.3, AC-8.4)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

ApprovalStatus = Literal["pending", "approved", "denied", "expired"]


class ToolApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    tool_call_id: str
    tool_name: str
    bot_id: uuid.UUID | None = None
    bot_name: str | None = None
    arguments: dict[str, Any]
    status: ApprovalStatus
    expires_at: datetime
    resolved_at: datetime | None = None
    created_at: datetime
