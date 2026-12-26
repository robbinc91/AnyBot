"""Per-user sandbox workspace confinement, file tools, and Docker/mock shell runner (AC-8.1–8.5)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import mimetypes
import os
import posixpath
import re
import shlex
import shutil
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.base import utcnow
from app.db.models import FileRecord
from app.services.files import (
    _TEXT_MIME_OVERRIDES,
    MAX_EXTRACTED_TEXT_CHARS,
    _resolve_user_file_path,
    sanitize_filename,
)

logger = logging.getLogger(__name__)

SANDBOX_UID = 10002
CONTAINER_WORKSPACE_PATH = "/workspace"
MAX_REL_PATH_CHARS = 4096
DEFAULT_FILE_READ_MAX_BYTES = 200_000
DEFAULT_LIST_MAX_DEPTH = 3
DEFAULT_LIST_MAX_ENTRIES = 500
MAX_AUTO_ARTIFACT_FILES = 10
MAX_AUTO_ARTIFACT_BYTES = 10 * 1024 * 1024  # 10 MiB per auto-registered shell artifact
_DOCKER_WAIT_BUFFER_SECONDS = 5.0
_DOCKER_CLEANUP_TIMEOUT_SECONDS = 10.0

_MOCK_SIMPLE_REDIRECT_RE = re.compile(r"^(?P<cmd>.+?)\s*>\s*(?P<target>[^>|&]+)$")
_SAFE_SUBPATH_RE = re.compile(r"^[A-Za-z0-9._-]+$")

# Optional httpx transport override for unit-testing Docker mode without a daemon.
_docker_transport_override: httpx.AsyncBaseTransport | None = None


class WorkspaceEscapeError(ValueError):
    """Raised when a path or symlink attempts to escape the user's workspace root."""


@dataclass(frozen=True)
class ShellResult:
    stdout: str
    stderr: str
    exit_code: int
    duration_ms: int
    timed_out: bool = False


def set_docker_transport_override(transport: httpx.AsyncBaseTransport | None) -> None:
    """Install or clear an httpx AsyncBaseTransport override for Docker API calls (tests)."""
    global _docker_transport_override
    _docker_transport_override = transport


def _apply_shared_perms(path: Path, gid: int, *, is_dir: bool) -> None:
    """Set group ownership to shared GID and 2770/0660 mode; ignore non-root errors."""
    try:
        os.chown(path, -1, gid)
    except OSError:
        # Expected when running non-root in unit tests or without CAP_CHOWN.
        pass
    try:
        os.chmod(path, 0o2770 if is_dir else 0o660)
    except OSError:
        pass


def get_user_workspace(user_id: uuid.UUID, settings: Settings) -> Path:
    """Return (and create if needed) the isolated per-user workspace directory."""
    root = Path(settings.workspaces_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    ws = root / str(user_id)
    ws.mkdir(parents=True, exist_ok=True)
    _apply_shared_perms(ws, settings.sandbox_shared_gid, is_dir=True)
    return ws.resolve()


def _rel_display(ws_root: Path, target: Path) -> str:
    try:
        rel = target.relative_to(ws_root)
    except ValueError:
        return "."
    text = rel.as_posix()
    return "." if text in ("", ".") else text


def resolve_workspace_path(
    workspace_root: Path,
    raw_path: str,
    *,
    allow_root: bool = False,
) -> Path:
    """Resolve a path strictly inside workspace_root, blocking traversal and symlink escapes."""
    if not isinstance(raw_path, str):
        raise WorkspaceEscapeError("Path must be a string.")
    if "\x00" in raw_path:
        raise WorkspaceEscapeError("Path must not contain null bytes.")
    if len(raw_path) > MAX_REL_PATH_CHARS:
        raise WorkspaceEscapeError("Path exceeds maximum allowed length.")

    normalized = raw_path.strip().replace("\\", "/")
    if not normalized:
        raise WorkspaceEscapeError("Path must not be empty.")

    # Allow explicit /workspace prefix (matches container cwd), reject any other absolute path.
    if normalized.startswith("/"):
        if normalized == CONTAINER_WORKSPACE_PATH or normalized == f"{CONTAINER_WORKSPACE_PATH}/":
            normalized = "."
        elif normalized.startswith(f"{CONTAINER_WORKSPACE_PATH}/"):
            normalized = normalized[len(CONTAINER_WORKSPACE_PATH) + 1 :]
        else:
            raise WorkspaceEscapeError(f"Absolute path outside {CONTAINER_WORKSPACE_PATH}: denied.")

    # Reject any lexical '..' escape even if it would loop back to the same user folder.
    depth = 0
    for part in normalized.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            depth -= 1
            if depth < 0:
                raise WorkspaceEscapeError("Path traversal outside workspace is not allowed.")
        else:
            depth += 1

    ws_root = workspace_root.resolve()
    candidate = ws_root if normalized == "." else ws_root / normalized

    # Check lexical target after resolving existing symlinks (including parent dirs for new files).
    resolved = candidate.resolve(strict=False)
    if resolved == ws_root:
        if not allow_root:
            raise WorkspaceEscapeError("Path must refer to an entry inside the workspace.")
        return ws_root
    if ws_root not in resolved.parents:
        raise WorkspaceEscapeError("Path escapes the workspace root (symlink or traversal).")

    # Additional guard: ensure no intermediate symlink resolves outside ws_root.
    rel_clean = posixpath.normpath(normalized)
    if rel_clean.startswith("..") or rel_clean.startswith("/"):
        raise WorkspaceEscapeError("Path traversal outside workspace is not allowed.")
    cur = ws_root
    for part in rel_clean.split("/"):
        if part in ("", "."):
            continue
        cur = cur / part
        if cur.is_symlink():
            link_target = cur.resolve(strict=False)
            if link_target != ws_root and ws_root not in link_target.parents:
                raise WorkspaceEscapeError("Symlink escapes the workspace root.")

    return resolved


def truncate_utf8_bytes(text: str, max_bytes: int) -> tuple[str, bool]:
    """Truncate text to at most max_bytes UTF-8 bytes without splitting a character."""
    if max_bytes <= 0:
        return ("", bool(text))
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return (text, False)
    cut = encoded[:max_bytes]
    # Walk back over any incomplete multi-byte UTF-8 sequence at the tail.
    end = len(cut)
    while end > 0 and (cut[end - 1] & 0xC0) == 0x80:
        end -= 1
    if end > 0 and (cut[end - 1] & 0xC0) == 0xC0:
        # Check whether the leading byte sequence is complete within cut.
        lead = cut[end - 1]
        if (lead & 0xE0) == 0xC0:
            needed = 2
        elif (lead & 0xF0) == 0xE0:
            needed = 3
        elif (lead & 0xF8) == 0xF0:
            needed = 4
        else:
            needed = 1
        if len(cut) - (end - 1) < needed:
            cut = cut[: end - 1]
    return (cut.decode("utf-8", errors="ignore"), True)


def _guess_mime_type(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in _TEXT_MIME_OVERRIDES:
        return _TEXT_MIME_OVERRIDES[ext]
    guessed = mimetypes.guess_type(filename)[0]
    return guessed or "application/octet-stream"


def _maybe_extract_text(data: bytes, mime_type: str) -> str | None:
    if not data:
        return ""
    if b"\x00" in data[:8192]:
        return None
    if mime_type.startswith("text/") or mime_type in (
        "application/json",
        "application/xml",
        "text/x-python",
    ):
        return data.decode("utf-8", errors="replace")[:MAX_EXTRACTED_TEXT_CHARS]
    return None


async def register_tool_file(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    message_id: uuid.UUID | None,
    bot_id: uuid.UUID | None,
    original_name: str,
    data: bytes,
    settings: Settings,
    mime_type: str | None = None,
) -> FileRecord:
    """Persist a tool-generated artifact under uploads/<user_id>/ and insert a FileRecord."""
    safe_original = (original_name or "output").strip() or "output"
    sanitized = sanitize_filename(safe_original)
    resolved_mime = mime_type or _guess_mime_type(sanitized)
    digest = hashlib.sha256(data).hexdigest()

    file_id = uuid.uuid4()
    storage_rel = f"{user_id}/{file_id}_{sanitized}"
    target = _resolve_user_file_path(settings.uploads_dir, user_id, storage_rel)

    def _write_sync() -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    await asyncio.to_thread(_write_sync)

    record = FileRecord(
        id=file_id,
        user_id=user_id,
        conversation_id=conversation_id,
        message_id=message_id,
        bot_id=bot_id,
        original_name=safe_original[:500],
        sanitized_name=sanitized,
        storage_path=storage_rel,
        mime_type=resolved_mime,
        size_bytes=len(data),
        kind="generated",
        source="tool",
        extracted_text=_maybe_extract_text(data, resolved_mime),
        sha256=digest,
        created_at=utcnow(),
    )
    db.add(record)
    try:
        await db.flush()
    except Exception:
        target.unlink(missing_ok=True)
        raise
    await db.refresh(record)
    return record


def stage_uploaded_files_in_workspace(
    attached_files: Sequence[FileRecord],
    *,
    user_id: uuid.UUID,
    settings: Settings,
) -> list[str]:
    """Copy uploaded conversation files into <user_workspace>/uploads/<file_id>_<safe_name>."""
    if not attached_files:
        return []
    ws = get_user_workspace(user_id, settings)
    uploads_ws = ws / "uploads"
    uploads_ws.mkdir(parents=True, exist_ok=True)
    _apply_shared_perms(uploads_ws, settings.sandbox_shared_gid, is_dir=True)

    staged: list[str] = []
    for rec in attached_files:
        if rec.user_id != user_id:
            logger.warning("Skipping staging of file %s owned by another user", rec.id)
            continue
        try:
            src = _resolve_user_file_path(settings.uploads_dir, user_id, rec.storage_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Skipping staging of file %s: %s", rec.id, type(exc).__name__)
            continue
        if not src.is_file():
            continue

        safe_name = sanitize_filename(rec.sanitized_name or rec.original_name)
        dest_rel = f"uploads/{rec.id}_{safe_name}"
        dst = resolve_workspace_path(ws, dest_rel)
        # Idempotent: skip rewriting when already staged with matching size.
        if dst.is_file() and dst.stat().st_size == src.stat().st_size:
            continue
        shutil.copyfile(src, dst)
        _apply_shared_perms(dst, settings.sandbox_shared_gid, is_dir=False)
        staged.append(f"{CONTAINER_WORKSPACE_PATH}/{dest_rel}")
    return staged


def file_read_tool(
    workspace_root: Path,
    path: str,
    *,
    max_bytes: int = DEFAULT_FILE_READ_MAX_BYTES,
) -> dict[str, Any]:
    """Read a UTF-8 text file strictly inside workspace_root."""
    ws = workspace_root.resolve()
    target = resolve_workspace_path(ws, path)
    rel = _rel_display(ws, target)
    if not target.exists():
        return {"path": rel, "error": f"File not found: {rel}"}
    if target.is_dir():
        return {"path": rel, "error": f"Path is a directory (use file_list): {rel}"}

    size_bytes = target.stat().st_size
    with target.open("rb") as fh:
        chunk = fh.read(max_bytes + 1)

    if b"\x00" in chunk[:8192]:
        return {"path": rel, "error": "Binary file cannot be read as UTF-8 text."}

    truncated = len(chunk) > max_bytes
    if truncated:
        raw = chunk[:max_bytes]
        end = len(raw)
        while end > 0 and (raw[end - 1] & 0xC0) == 0x80:
            end -= 1
        if end > 0 and (raw[end - 1] & 0xC0) == 0xC0:
            lead = raw[end - 1]
            needed = 2 if (lead & 0xE0) == 0xC0 else 3 if (lead & 0xF0) == 0xE0 else 4
            if len(raw) - (end - 1) < needed:
                raw = raw[: end - 1]
    else:
        raw = chunk

    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"path": rel, "error": "File is not valid UTF-8 text."}

    return {
        "path": rel,
        "content": content,
        "size_bytes": size_bytes,
        "truncated": truncated,
    }


def file_write_tool(
    workspace_root: Path,
    path: str,
    content: str,
    *,
    shared_gid: int = 10001,
) -> tuple[dict[str, Any], Path, bytes]:
    """Write UTF-8 text content strictly inside workspace_root atomically."""
    ws = workspace_root.resolve()
    target = resolve_workspace_path(ws, path)
    if target.exists() and target.is_dir():
        raise WorkspaceEscapeError("Cannot overwrite a directory.")

    # Create parent directories inside workspace and apply shared group permissions.
    missing_parents: list[Path] = []
    cur = target.parent
    while cur != ws and ws in cur.parents and not cur.exists():
        missing_parents.append(cur)
        cur = cur.parent
    target.parent.mkdir(parents=True, exist_ok=True)
    for d in reversed(missing_parents):
        _apply_shared_perms(d, shared_gid, is_dir=True)

    raw_bytes = content.encode("utf-8")
    tmp_path = target.parent / f".tmp-{uuid.uuid4().hex}"
    try:
        tmp_path.write_bytes(raw_bytes)
        _apply_shared_perms(tmp_path, shared_gid, is_dir=False)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    rel = _rel_display(ws, target)
    digest = hashlib.sha256(raw_bytes).hexdigest()
    result = {
        "path": rel,
        "bytes_written": len(raw_bytes),
        "sha256": digest,
    }
    return result, target, raw_bytes


def file_list_tool(
    workspace_root: Path,
    path: str = ".",
    *,
    max_depth: int = DEFAULT_LIST_MAX_DEPTH,
    max_entries: int = DEFAULT_LIST_MAX_ENTRIES,
) -> dict[str, Any]:
    """List files/directories inside workspace_root, skipping escaped symlinks."""
    ws = workspace_root.resolve()
    target = resolve_workspace_path(ws, path, allow_root=True)
    rel = _rel_display(ws, target)
    if not target.exists():
        return {"path": rel, "error": f"Directory not found: {rel}"}
    if not target.is_dir():
        return {"path": rel, "error": f"Path is not a directory: {rel}"}

    entries: list[dict[str, Any]] = []
    truncated = False

    def _walk(directory: Path, depth: int) -> None:
        nonlocal truncated
        if depth > max_depth or truncated:
            return
        try:
            children = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for child in children:
            if len(entries) >= max_entries:
                truncated = True
                return
            if child.is_symlink():
                link_resolved = child.resolve(strict=False)
                if link_resolved != ws and ws not in link_resolved.parents:
                    # Skip symlinks escaping the user's workspace root.
                    continue
                entries.append(
                    {
                        "path": _rel_display(ws, child),
                        "name": child.name,
                        "type": "symlink",
                        "size_bytes": None,
                    }
                )
                continue
            child_resolved = child.resolve(strict=False)
            if ws not in child_resolved.parents:
                continue
            if child.is_dir():
                entries.append(
                    {
                        "path": _rel_display(ws, child),
                        "name": child.name,
                        "type": "dir",
                        "size_bytes": None,
                    }
                )
                if depth < max_depth:
                    _walk(child, depth + 1)
            else:
                try:
                    size_bytes: int | None = child.stat().st_size
                except OSError:
                    size_bytes = None
                entries.append(
                    {
                        "path": _rel_display(ws, child),
                        "name": child.name,
                        "type": "file",
                        "size_bytes": size_bytes,
                    }
                )

    _walk(target, 1)
    return {"path": rel, "entries": entries, "truncated": truncated}


def snapshot_workspace_files(workspace_root: Path) -> dict[str, tuple[int, int]]:
    """Return {rel_path: (mtime_ns, size)} for regular non-upload files in workspace."""
    ws = workspace_root.resolve()
    snap: dict[str, tuple[int, int]] = {}
    if not ws.is_dir():
        return snap
    for dirpath, dirnames, filenames in os.walk(ws, followlinks=False):
        dp = Path(dirpath)
        if dp == ws and "uploads" in dirnames:
            dirnames.remove("uploads")
        dirnames[:] = [d for d in dirnames if not (dp / d).is_symlink()]
        for fname in filenames:
            fp = dp / fname
            if fp.is_symlink():
                continue
            try:
                resolved = fp.resolve(strict=True)
                if ws not in resolved.parents:
                    continue
                st = fp.stat()
            except OSError:
                continue
            snap[_rel_display(ws, fp)] = (st.st_mtime_ns, st.st_size)
    return snap


def _collect_changed_workspace_files(
    workspace_root: Path, before: dict[str, tuple[int, int]]
) -> list[tuple[str, bytes]]:
    after = snapshot_workspace_files(workspace_root)
    ws = workspace_root.resolve()
    changed = [rel for rel, sig in sorted(after.items()) if before.get(rel) != sig]
    collected: list[tuple[str, bytes]] = []
    for rel in changed[:MAX_AUTO_ARTIFACT_FILES]:
        try:
            fp = resolve_workspace_path(ws, rel)
        except WorkspaceEscapeError:
            continue
        if not fp.is_file():
            continue
        try:
            if fp.stat().st_size > MAX_AUTO_ARTIFACT_BYTES:
                continue
            data = fp.read_bytes()
        except OSError:
            continue
        collected.append((fp.name, data))
    return collected


async def register_changed_workspace_files(
    db: AsyncSession,
    *,
    workspace_root: Path,
    before: dict[str, tuple[int, int]],
    user_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    message_id: uuid.UUID | None,
    bot_id: uuid.UUID | None,
    settings: Settings,
) -> list[str]:
    """Register newly created or modified workspace files as downloadable tool FileRecords."""
    collected = await asyncio.to_thread(_collect_changed_workspace_files, workspace_root, before)
    ids: list[str] = []
    for fname, data in collected:
        rec = await register_tool_file(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            message_id=message_id,
            bot_id=bot_id,
            original_name=fname,
            data=data,
            settings=settings,
        )
        ids.append(str(rec.id))
    return ids


# ---- Docker Engine API runner ------------------------------------------------


def _make_docker_client(docker_host: str, *, timeout: float) -> httpx.AsyncClient:
    """Create an httpx.AsyncClient pointing at tcp://, http(s)://, or unix:// Docker API."""
    if _docker_transport_override is not None:
        return httpx.AsyncClient(
            base_url="http://docker-proxy",
            transport=_docker_transport_override,
            timeout=timeout,
        )
    host = (docker_host or "tcp://docker-proxy:2375").strip()
    if host.startswith("unix://"):
        sock_path = host[len("unix://") :]
        transport = httpx.AsyncHTTPTransport(uds=sock_path)
        return httpx.AsyncClient(base_url="http://localhost", transport=transport, timeout=timeout)
    if host.startswith("tcp://"):
        base_url = "http://" + host[len("tcp://") :]
    elif host.startswith(("http://", "https://")):
        base_url = host
    else:
        base_url = f"http://{host}"
    return httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout)


def build_container_create_payload(
    command: str,
    *,
    workspace_root: Path,
    cpu_limit: float,
    memory_mb: int,
    settings: Settings,
) -> dict[str, Any]:
    """Build hardened Docker Engine POST /containers/create payload."""
    user_subdir = workspace_root.name
    volume_name = settings.sandbox_workspaces_volume.strip()
    if volume_name:
        if not _SAFE_SUBPATH_RE.match(user_subdir):
            raise WorkspaceEscapeError(f"Invalid workspace directory name: {user_subdir!r}")
        mount: dict[str, Any] = {
            "Type": "volume",
            "Source": volume_name,
            "Target": CONTAINER_WORKSPACE_PATH,
            "ReadOnly": False,
            "VolumeOptions": {"Subpath": user_subdir},
        }
    else:
        mount = {
            "Type": "bind",
            "Source": str(workspace_root.resolve()),
            "Target": CONTAINER_WORKSPACE_PATH,
            "ReadOnly": False,
        }

    memory_bytes = int(memory_mb) * 1024 * 1024
    nano_cpus = max(100_000_000, int(float(cpu_limit) * 1_000_000_000))
    tmpfs_opts = f"rw,noexec,nosuid,nodev,size={settings.sandbox_tmpfs_size}"

    return {
        "Image": settings.sandbox_image,
        "Cmd": ["/bin/sh", "-c", command],
        "WorkingDir": CONTAINER_WORKSPACE_PATH,
        "User": f"{SANDBOX_UID}:{settings.sandbox_shared_gid}",
        "AttachStdout": True,
        "AttachStderr": True,
        "Tty": False,
        "NetworkDisabled": True,
        "Env": [
            "HOME=/tmp",  # noqa: S108 - isolated container tmpfs
            "TMPDIR=/tmp",  # noqa: S108 - isolated container tmpfs
            "PATH=/usr/local/bin:/usr/bin:/bin",
            "LANG=C.UTF-8",
            "PYTHONDONTWRITEBYTECODE=1",
            "PYTHONUNBUFFERED=1",
        ],
        "HostConfig": {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "Tmpfs": {"/tmp": tmpfs_opts},  # noqa: S108 - isolated container tmpfs
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges:true"],
            "PidsLimit": int(settings.sandbox_pids_limit),
            "NanoCpus": nano_cpus,
            "Memory": memory_bytes,
            "MemorySwap": memory_bytes,
            "AutoRemove": False,
            "Mounts": [mount],
        },
    }


def demux_docker_logs(raw: bytes) -> tuple[str, str]:
    """Decode Docker multiplexed log stream (8-byte header frames) into (stdout, stderr)."""
    if not raw:
        return ("", "")
    stdout_parts: list[bytes] = []
    stderr_parts: list[bytes] = []
    idx = 0
    total = len(raw)
    parsed_any = False

    while idx + 8 <= total:
        stream_type = raw[idx]
        if stream_type not in (0, 1, 2) or raw[idx + 1 : idx + 4] != b"\x00\x00\x00":
            break
        frame_len = int.from_bytes(raw[idx + 4 : idx + 8], "big")
        if idx + 8 + frame_len > total:
            break
        payload = raw[idx + 8 : idx + 8 + frame_len]
        if stream_type == 2:
            stderr_parts.append(payload)
        else:
            stdout_parts.append(payload)
        idx += 8 + frame_len
        parsed_any = True

    if not parsed_any:
        return (raw.decode("utf-8", errors="replace"), "")
    return (
        b"".join(stdout_parts).decode("utf-8", errors="replace"),
        b"".join(stderr_parts).decode("utf-8", errors="replace"),
    )


async def _cleanup_container(client: httpx.AsyncClient, container_id: str) -> None:
    try:
        await client.delete(
            f"/containers/{container_id}",
            params={"force": "1"},
            timeout=_DOCKER_CLEANUP_TIMEOUT_SECONDS,
        )
    except Exception:  # noqa: BLE001
        logger.warning("Failed to force-remove sandbox container %s", container_id[:12])


async def _kill_container(client: httpx.AsyncClient, container_id: str) -> None:
    try:
        await client.post(
            f"/containers/{container_id}/kill",
            timeout=_DOCKER_CLEANUP_TIMEOUT_SECONDS,
        )
    except Exception:  # noqa: BLE001
        logger.debug("Best-effort kill skipped for sandbox container %s", container_id[:12])


async def _run_shell_docker(
    command: str,
    *,
    workspace_root: Path,
    cpu_limit: float,
    memory_mb: int,
    timeout_seconds: int,
    settings: Settings,
) -> ShellResult:
    started = time.monotonic()
    payload = build_container_create_payload(
        command,
        workspace_root=workspace_root,
        cpu_limit=cpu_limit,
        memory_mb=memory_mb,
        settings=settings,
    )
    container_id: str | None = None
    timed_out = False
    exit_code = -1
    stdout = ""
    stderr = ""

    async with _make_docker_client(
        settings.docker_host,
        timeout=max(10.0, float(timeout_seconds) + _DOCKER_WAIT_BUFFER_SECONDS),
    ) as client:
        try:
            create_resp = await client.post("/containers/create", json=payload)
            if create_resp.status_code not in (200, 201):
                elapsed = int((time.monotonic() - started) * 1000)
                return ShellResult(
                    stdout="",
                    stderr=f"Sandbox container create failed ({create_resp.status_code}).",
                    exit_code=125,
                    duration_ms=elapsed,
                )
            container_id = str(create_resp.json()["Id"])

            start_resp = await client.post(f"/containers/{container_id}/start")
            if start_resp.status_code not in (200, 204, 304):
                elapsed = int((time.monotonic() - started) * 1000)
                return ShellResult(
                    stdout="",
                    stderr=f"Sandbox container start failed ({start_resp.status_code}).",
                    exit_code=125,
                    duration_ms=elapsed,
                )

            try:
                wait_resp = await asyncio.wait_for(
                    client.post(f"/containers/{container_id}/wait"),
                    timeout=float(timeout_seconds),
                )
                if wait_resp.status_code == 200:
                    exit_code = int(wait_resp.json().get("StatusCode", -1))
            except TimeoutError:
                timed_out = True
                exit_code = 124
                await _kill_container(client, container_id)
            except asyncio.CancelledError:
                await asyncio.shield(_kill_container(client, container_id))
                raise

            logs_resp = await client.get(
                f"/containers/{container_id}/logs",
                params={"stdout": "1", "stderr": "1", "timestamps": "0"},
                timeout=_DOCKER_CLEANUP_TIMEOUT_SECONDS,
            )
            if logs_resp.status_code == 200:
                stdout, stderr = demux_docker_logs(logs_resp.content)
            if timed_out:
                timeout_msg = f"Command timed out after {timeout_seconds}s."
                stderr = f"{stderr}\n{timeout_msg}".strip() if stderr else timeout_msg
        except asyncio.CancelledError:
            if container_id is not None:
                await asyncio.shield(_cleanup_container(client, container_id))
            raise
        except httpx.HTTPError as exc:
            stderr = f"Docker sandbox error: {type(exc).__name__}: {exc}"
            exit_code = 125
        finally:
            if container_id is not None:
                await asyncio.shield(_cleanup_container(client, container_id))

    duration_ms = int((time.monotonic() - started) * 1000)
    return ShellResult(
        stdout=stdout,
        stderr=stderr,
        exit_code=exit_code,
        duration_ms=duration_ms,
        timed_out=timed_out,
    )


# ---- Deterministic mock runner (unit/integration tests) ----------------------


async def _run_shell_mock(
    command: str,
    *,
    workspace_root: Path,
    timeout_seconds: int,
    settings: Settings,
) -> ShellResult:
    """Safe, deterministic mock shell runner for tests (no host shell execution)."""
    started = time.monotonic()
    cmd = command.strip()

    # Support optional simple redirection into a confined workspace file: "echo hi > out.txt"
    redirect_target: str | None = None
    match = _MOCK_SIMPLE_REDIRECT_RE.match(cmd)
    if match and not cmd.startswith("stderr:"):
        cmd = match.group("cmd").strip()
        redirect_target = match.group("target").strip().strip("'\"")

    try:
        tokens = shlex.split(cmd)
    except ValueError as exc:
        return ShellResult(
            stdout="",
            stderr=f"Parse error: {exc}\n",
            exit_code=2,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    if not tokens:
        return ShellResult(stdout="", stderr="", exit_code=0, duration_ms=0)

    prog = tokens[0]
    args = tokens[1:]
    stdout = ""
    stderr = ""
    exit_code = 0

    if prog == "sleep" and args:
        try:
            delay = max(0.0, float(args[0]))
        except ValueError:
            return ShellResult(
                stdout="",
                stderr=f"sleep: invalid time interval {args[0]!r}\n",
                exit_code=1,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        try:
            await asyncio.wait_for(asyncio.sleep(delay), timeout=float(timeout_seconds))
        except TimeoutError:
            return ShellResult(
                stdout="",
                stderr=f"Command timed out after {timeout_seconds}s.",
                exit_code=124,
                duration_ms=int((time.monotonic() - started) * 1000),
                timed_out=True,
            )
    elif prog == "exit":
        try:
            exit_code = int(args[0]) if args else 0
        except ValueError:
            exit_code = 2
    elif prog == "pwd":
        stdout = f"{CONTAINER_WORKSPACE_PATH}\n"
    elif prog == "echo":
        stdout = " ".join(args) + "\n"
    elif prog == "echo_bytes" and args:
        count = max(0, min(int(args[0]), 2_000_000))
        pattern = args[1] if len(args) > 1 else "a"
        stdout = (pattern * ((count // max(1, len(pattern.encode("utf-8")))) + 1))[:count]
        # Ensure exact UTF-8 char boundary when count refers to bytes or chars.
        if len(pattern.encode("utf-8")) > 1:
            repeats = (count // len(pattern.encode("utf-8"))) + 2
            stdout = pattern * repeats
    elif prog == "stderr_echo":
        stderr = " ".join(args) + "\n"
        exit_code = 1
    elif prog.startswith("stderr:"):
        stderr = cmd[len("stderr:") :].lstrip() + "\n"
        exit_code = 1
    elif prog == "cat" and args:
        parts: list[str] = []
        for p in args:
            try:
                res = file_read_tool(workspace_root, p)
            except WorkspaceEscapeError as exc:
                stderr += f"cat: {exc}\n"
                exit_code = 1
                continue
            if res.get("error"):
                stderr += f"cat: {res['error']}\n"
                exit_code = 1
            else:
                parts.append(str(res["content"]))
        stdout = "".join(parts)
    elif prog == "ls":
        target = args[0] if args else "."
        try:
            res = file_list_tool(workspace_root, target, max_depth=1)
        except WorkspaceEscapeError as exc:
            stderr = f"ls: {exc}\n"
            exit_code = 1
        else:
            if res.get("error"):
                stderr = f"ls: {res['error']}\n"
                exit_code = 2
            else:
                names = [e["name"] for e in res["entries"]]
                stdout = ("\n".join(names) + "\n") if names else ""
    else:
        stdout = f"[mock-sandbox] {cmd}\n"

    if redirect_target and exit_code == 0:
        try:
            file_write_tool(
                workspace_root,
                redirect_target,
                stdout,
                shared_gid=settings.sandbox_shared_gid,
            )
            stdout = ""
        except WorkspaceEscapeError as exc:
            stderr = f"redirect: {exc}\n"
            stdout = ""
            exit_code = 1

    return ShellResult(
        stdout=stdout,
        stderr=stderr,
        exit_code=exit_code,
        duration_ms=max(1, int((time.monotonic() - started) * 1000)),
        timed_out=False,
    )


async def run_shell_command(
    command: str,
    *,
    workspace_root: Path,
    cpu_limit: float,
    memory_mb: int,
    timeout_seconds: int,
    settings: Settings,
) -> ShellResult:
    """Execute a shell command in either Docker sandbox mode or mock test mode."""
    mode = (settings.sandbox_mode or "docker").strip().lower()
    if mode == "mock":
        return await _run_shell_mock(
            command,
            workspace_root=workspace_root,
            timeout_seconds=timeout_seconds,
            settings=settings,
        )
    if mode == "docker":
        return await _run_shell_docker(
            command,
            workspace_root=workspace_root,
            cpu_limit=cpu_limit,
            memory_mb=memory_mb,
            timeout_seconds=timeout_seconds,
            settings=settings,
        )
    return ShellResult(
        stdout="",
        stderr=f"Unsupported SANDBOX_MODE: {settings.sandbox_mode!r}.",
        exit_code=125,
        duration_ms=0,
    )
