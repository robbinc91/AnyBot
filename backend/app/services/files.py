"""File upload validation, sanitization, text/PDF extraction, and isolated storage."""

import asyncio
import hashlib
import io
import mimetypes
import re
import unicodedata
import uuid
from pathlib import Path

from fastapi import UploadFile
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import Bot, Conversation, FileRecord, User
from app.services.settings import KEY_MAX_UPLOAD_BYTES, get_setting

UPLOAD_CHUNK_SIZE = 64 * 1024  # 64 KiB
MAX_EXTRACTED_TEXT_CHARS = 200_000
MAX_SANITIZED_NAME_LEN = 100

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
PDF_EXTENSIONS = frozenset({".pdf"})
TEXT_EXTENSIONS = frozenset(
    {
        ".txt",
        ".md",
        ".markdown",
        ".csv",
        ".json",
        ".yaml",
        ".yml",
        ".xml",
        ".toml",
        ".ini",
        ".cfg",
        ".log",
        ".py",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".css",
        ".sql",
        ".sh",
        ".bash",
        ".go",
        ".rs",
        ".java",
        ".c",
        ".cpp",
        ".h",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
        ".kt",
        ".swift",
        ".r",
        ".tex",
    }
)
DISALLOWED_EXTENSIONS = frozenset(
    {
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".bat",
        ".cmd",
        ".msi",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".html",
        ".htm",
        ".xhtml",
        ".svg",
        ".svgz",
    }
)

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")
_MULTI_DOT_RE = re.compile(r"\.{2,}")

_TEXT_MIME_OVERRIDES: dict[str, str] = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".yaml": "text/yaml",
    ".yml": "text/yaml",
    ".toml": "text/plain",
    ".py": "text/x-python",
    ".ts": "text/typescript",
    ".tsx": "text/typescript",
    ".js": "text/javascript",
    ".jsx": "text/javascript",
    ".sh": "text/x-shellscript",
    ".log": "text/plain",
    ".txt": "text/plain",
}


def sanitize_filename(original_name: str | None) -> str:
    """Return a safe basename restricted to [A-Za-z0-9._-] with bounded length."""
    raw = (original_name or "file").replace("\\", "/")
    base = raw.split("/")[-1]
    normalized = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii")
    cleaned = _SAFE_NAME_RE.sub("_", normalized)
    cleaned = _MULTI_DOT_RE.sub(".", cleaned)
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", cleaned).strip("._-")
    if not cleaned:
        return "file"
    if len(cleaned) <= MAX_SANITIZED_NAME_LEN:
        return cleaned
    if "." in cleaned:
        stem, ext = cleaned.rsplit(".", 1)
        ext = ext[:16]
        keep = max(1, MAX_SANITIZED_NAME_LEN - len(ext) - 1)
        return f"{stem[:keep]}.{ext}"
    return cleaned[:MAX_SANITIZED_NAME_LEN]


def _detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _looks_like_disallowed_binary_or_markup(data: bytes) -> bool:
    if data.startswith((b"MZ", b"\x7fELF", b"\xfe\xed\xfa", b"\xcf\xfa\xed\xfe")):
        return True
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b", b"Rar!", b"7z\xbc\xaf")):
        return True
    head = data[:512].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html", b"<svg", b"<?xml")) and (
        b"<html" in head or b"<svg" in head
    ):
        return True
    return False


def _detect_and_validate_mime(
    *,
    filename: str,
    claimed_content_type: str | None,
    data: bytes,
) -> tuple[str, str]:
    """Validate uploaded bytes server-side. Returns (mime_type, kind)."""
    ext = Path(filename.lower()).suffix
    if ext in DISALLOWED_EXTENSIONS:
        raise AppError(415, f"File type '{ext}' is not supported.", "unsupported_media_type")

    if _looks_like_disallowed_binary_or_markup(data):
        raise AppError(415, "File content type is not supported.", "unsupported_media_type")

    claimed = (claimed_content_type or "").split(";", 1)[0].strip().lower()

    # Raster images must match real magic bytes (blocks fake.png, HTML-as-image, SVG, etc.).
    magic_img = _detect_image_mime(data)
    if magic_img is not None:
        return magic_img, "image"
    if ext in IMAGE_EXTENSIONS or claimed.startswith("image/"):
        raise AppError(
            415,
            "Invalid or unsupported image file (allowed: PNG, JPG, WEBP).",
            "unsupported_media_type",
        )

    # PDF must have %PDF- header.
    if data.startswith(b"%PDF-"):
        return "application/pdf", "document"
    if ext in PDF_EXTENSIONS or claimed == "application/pdf":
        raise AppError(415, "Invalid PDF file.", "unsupported_media_type")

    # Text / Markdown / CSV / JSON / code files.
    if ext in TEXT_EXTENSIONS:
        if b"\x00" in data[:8192]:
            raise AppError(
                415,
                "Binary content is not allowed for text/code uploads.",
                "unsupported_media_type",
            )
        guessed = _TEXT_MIME_OVERRIDES.get(ext) or mimetypes.guess_type(filename)[0] or "text/plain"
        return guessed, "document"

    # Fallback: reject unknown extensions.
    raise AppError(
        415,
        "Unsupported file type. Allowed: PNG, JPG, WEBP, PDF, TXT, MD, CSV, JSON, and code files.",
        "unsupported_media_type",
    )


def _extract_pdf_text_sync(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        parts: list[str] = []
        total = 0
        for page in reader.pages:
            page_text = page.extract_text() or ""
            if page_text:
                parts.append(page_text)
                total += len(page_text)
                if total >= MAX_EXTRACTED_TEXT_CHARS:
                    break
        return "\n\n".join(parts)[:MAX_EXTRACTED_TEXT_CHARS]
    except Exception:  # noqa: BLE001 - corrupt/scanned PDFs must not trigger 500
        return ""


async def _extract_text(data: bytes, mime_type: str, kind: str) -> str | None:
    if kind == "image":
        return None
    if not data:
        return ""
    if mime_type == "application/pdf":
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _extract_pdf_text_sync, data)
    try:
        text_val = data.decode("utf-8")
    except UnicodeDecodeError:
        text_val = data.decode("latin-1", errors="replace")
    return text_val[:MAX_EXTRACTED_TEXT_CHARS]


def _resolve_user_file_path(uploads_dir: str, user_id: uuid.UUID, storage_path: str) -> Path:
    root = Path(uploads_dir).resolve()
    user_root = (root / str(user_id)).resolve()
    target = (root / storage_path).resolve()
    if user_root not in target.parents:
        raise AppError(404, "File not found.", "not_found")
    return target


async def read_upload_limited(upload: UploadFile, max_bytes: int) -> bytes:
    """Read upload in chunks, aborting immediately if actual bytes exceed max_bytes."""
    buf = bytearray()
    while True:
        chunk = await upload.read(UPLOAD_CHUNK_SIZE)
        if not chunk:
            break
        if len(buf) + len(chunk) > max_bytes:
            raise AppError(
                413,
                f"File exceeds maximum allowed size of {max_bytes} bytes.",
                "file_too_large",
            )
        buf.extend(chunk)
    return bytes(buf)


async def upload_file(
    db: AsyncSession,
    *,
    upload: UploadFile,
    user: User,
    settings: Settings,
    conversation_id: uuid.UUID | None = None,
    bot_id: uuid.UUID | None = None,
) -> FileRecord:
    if conversation_id is not None:
        conv_res = await db.execute(
            select(Conversation.id).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user.id,
            )
        )
        if conv_res.scalar_one_or_none() is None:
            raise AppError(404, "Conversation not found.", "not_found")

    if bot_id is not None:
        bot_res = await db.execute(select(Bot.id).where(Bot.id == bot_id, Bot.user_id == user.id))
        if bot_res.scalar_one_or_none() is None:
            raise AppError(404, "Bot not found.", "not_found")

    configured_max = await get_setting(db, KEY_MAX_UPLOAD_BYTES, settings.max_upload_bytes)
    max_bytes = int(configured_max) if configured_max else settings.max_upload_bytes

    data = await read_upload_limited(upload, max_bytes)
    original_name = (upload.filename or "file").strip() or "file"
    sanitized = sanitize_filename(original_name)
    mime_type, kind = _detect_and_validate_mime(
        filename=original_name,
        claimed_content_type=upload.content_type,
        data=data,
    )
    extracted_text = await _extract_text(data, mime_type, kind)
    digest = hashlib.sha256(data).hexdigest()

    file_id = uuid.uuid4()
    storage_rel = f"{user.id}/{file_id}_{sanitized}"
    target = _resolve_user_file_path(settings.uploads_dir, user.id, storage_rel)

    def _write_sync() -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    await asyncio.to_thread(_write_sync)

    record = FileRecord(
        id=file_id,
        user_id=user.id,
        conversation_id=conversation_id,
        message_id=None,
        bot_id=bot_id,
        original_name=original_name[:500],
        sanitized_name=sanitized,
        storage_path=storage_rel,
        mime_type=mime_type,
        size_bytes=len(data),
        kind=kind,
        source="upload",
        extracted_text=extracted_text,
        sha256=digest,
        created_at=utcnow(),
    )
    db.add(record)
    try:
        await db.commit()
    except Exception:
        target.unlink(missing_ok=True)
        raise
    await db.refresh(record)
    return record


async def list_files(
    db: AsyncSession,
    *,
    user: User,
    conversation_id: uuid.UUID | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[FileRecord]:
    stmt = select(FileRecord).where(FileRecord.user_id == user.id)
    if conversation_id is not None:
        stmt = stmt.where(FileRecord.conversation_id == conversation_id)
    stmt = stmt.order_by(FileRecord.created_at.desc()).limit(limit).offset(offset)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_owned_file(db: AsyncSession, *, file_id: uuid.UUID, user: User) -> FileRecord:
    result = await db.execute(
        select(FileRecord).where(FileRecord.id == file_id, FileRecord.user_id == user.id)
    )
    record = result.scalar_one_or_none()
    if record is None:
        raise AppError(404, "File not found.", "not_found")
    return record


def read_file_bytes(record: FileRecord, settings: Settings) -> bytes:
    target = _resolve_user_file_path(settings.uploads_dir, record.user_id, record.storage_path)
    if not target.is_file():
        raise AppError(404, "File content not found on disk.", "not_found")
    return target.read_bytes()


async def delete_file(
    db: AsyncSession,
    *,
    file_id: uuid.UUID,
    user: User,
    settings: Settings,
) -> None:
    record = await get_owned_file(db, file_id=file_id, user=user)
    target = _resolve_user_file_path(settings.uploads_dir, record.user_id, record.storage_path)
    await db.delete(record)
    await db.commit()
    target.unlink(missing_ok=True)
