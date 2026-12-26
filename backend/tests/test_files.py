"""Tests for file uploads, validation, PDF/text extraction, vision notice, and isolation."""

import io
import json
import uuid
from pathlib import Path

import httpx
from pypdf import PdfWriter

from app.core.config import Settings
from app.db.models import FileRecord
from app.services.files import sanitize_filename
from app.services.providers import set_transport_override
from tests.conftest import create_and_login_user, setup_admin

# Minimal valid 1x1 PNG, JPEG header, and WEBP header bytes.
MIN_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15c\x44\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
    b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB\x60\x82"
)
MIN_JPG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
MIN_WEBP = b"RIFF\x14\x00\x00\x00WEBPVP8 \x08\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"


def _make_pdf_with_text(text_content: str) -> bytes:
    """Create a minimal valid single-page PDF containing text_content."""
    safe = text_content.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
            + stream
            + b"\nendstream endobj\n"
        ),
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(out.tell())
        out.write(obj)
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n".encode("ascii"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return out.getvalue()


def test_filename_sanitization():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename(r"..\..\windows\system32\evil.py") == "evil.py"
    name = sanitize_filename("héllo wörld!@#$" + ("a" * 300) + ".txt")
    assert len(name) <= 100
    assert name.endswith(".txt")
    assert all(ch.isalnum() or ch in "._-" for ch in name)


async def test_file_uploads_validation_extraction_and_download(
    client, db_session, test_settings: Settings
):
    admin = await setup_admin(client)
    hdr = {"Authorization": f"Bearer {admin['access_token']}"}
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice@example.test", username="alice"
    )
    alice_hdr = {"Authorization": f"Bearer {alice['access_token']}"}

    # Images (PNG, JPG, WEBP)
    for fname, raw, mime in [
        ("image.png", MIN_PNG, "image/png"),
        ("photo.jpg", MIN_JPG, "image/jpeg"),
        ("pic.webp", MIN_WEBP, "image/webp"),
    ]:
        r = await client.post("/api/v1/files", headers=hdr, files={"file": (fname, raw, mime)})
        assert r.status_code == 201, r.text
        meta = r.json()
        assert meta["kind"] == "image"
        assert meta["mime_type"] == mime
        assert "storage_path" not in meta

        dl = await client.get(f"/api/v1/files/{meta['id']}/content", headers=hdr)
        assert dl.status_code == 200
        assert dl.content == raw
        assert dl.headers["x-content-type-options"] == "nosniff"
        assert dl.headers["content-disposition"].startswith("inline;")

        # Cross-user download blocked with 404.
        assert (
            await client.get(f"/api/v1/files/{meta['id']}/content", headers=alice_hdr)
        ).status_code == 404

    # PDF extraction
    pdf_bytes = _make_pdf_with_text("PDF-MARKER-7731")
    pdf_resp = await client.post(
        "/api/v1/files",
        headers=hdr,
        files={"file": ("doc.pdf", pdf_bytes, "application/pdf")},
    )
    assert pdf_resp.status_code == 201
    assert "PDF-MARKER-7731" in (pdf_resp.json()["extracted_text"] or "")

    # Corrupt PDF -> no 500
    corrupt_resp = await client.post(
        "/api/v1/files",
        headers=hdr,
        files={"file": ("corrupt.pdf", b"%PDF-1.4\ngarbage", "application/pdf")},
    )
    assert corrupt_resp.status_code == 201
    assert corrupt_resp.json()["extracted_text"] == ""

    # Blank/scanned PDF via pypdf -> no 500
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    blank_buf = io.BytesIO()
    writer.write(blank_buf)
    scanned_resp = await client.post(
        "/api/v1/files",
        headers=hdr,
        files={"file": ("scanned.pdf", blank_buf.getvalue(), "application/pdf")},
    )
    assert scanned_resp.status_code == 201
    assert scanned_resp.json()["extracted_text"] == ""

    # Text/code/empty files
    for fname, raw in [
        ("notes.txt", b"hello notes"),
        ("readme.md", b"# Heading"),
        ("data.csv", b"a,b\n1,2"),
        ("config.json", b'{"ok":true}'),
        ("script.py", b"print('hi')"),
        ("main.ts", b"export const x = 1;"),
        ("empty.txt", b""),
    ]:
        r = await client.post(
            "/api/v1/files", headers=hdr, files={"file": (fname, raw, "text/plain")}
        )
        assert r.status_code == 201, f"{fname}: {r.text}"
        assert r.json()["kind"] == "document"

    # Disallowed types & fake image rejected with 415.
    for fname, raw, mime in [
        ("fake.png", b"not actually a png", "image/png"),
        ("malware.exe", b"MZ\x90\x00", "application/octet-stream"),
        ("archive.zip", b"PK\x03\x04fake", "application/zip"),
        ("page.html", b"<html><script>alert(1)</script></html>", "text/html"),
        ("icon.svg", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "image/svg+xml"),
    ]:
        r = await client.post("/api/v1/files", headers=hdr, files={"file": (fname, raw, mime)})
        assert r.status_code == 415, f"{fname} expected 415, got {r.status_code}"

    # Size limit via admin setting (413, no file left on disk).
    await client.patch("/api/v1/admin/settings", headers=hdr, json={"max_upload_bytes": 100})
    exact_ok = await client.post(
        "/api/v1/files", headers=hdr, files={"file": ("exact.txt", b"a" * 100, "text/plain")}
    )
    assert exact_ok.status_code == 201
    over_err = await client.post(
        "/api/v1/files", headers=hdr, files={"file": ("over.txt", b"a" * 101, "text/plain")}
    )
    assert over_err.status_code == 413
    assert over_err.json()["code"] == "file_too_large"
    await client.patch("/api/v1/admin/settings", headers=hdr, json={"max_upload_bytes": 26214400})

    # Seeded tool-generated file (kind='generated', source='tool') downloadable by owner only.
    gen_id = uuid.uuid4()
    gen_rel = f"{admin['user']['id']}/{gen_id}_report.csv"
    gen_path = Path(test_settings.uploads_dir) / gen_rel
    gen_path.parent.mkdir(parents=True, exist_ok=True)
    gen_path.write_bytes(b"col1,col2\n1,2\n")
    db_session.add(
        FileRecord(
            id=gen_id,
            user_id=uuid.UUID(admin["user"]["id"]),
            original_name="report.csv",
            sanitized_name="report.csv",
            storage_path=gen_rel,
            mime_type="text/csv",
            size_bytes=14,
            kind="generated",
            source="tool",
            extracted_text="col1,col2\n1,2\n",
            sha256="0" * 64,
        )
    )
    await db_session.commit()

    gen_dl = await client.get(f"/api/v1/files/{gen_id}/content", headers=hdr)
    assert gen_dl.status_code == 200
    assert gen_dl.content == b"col1,col2\n1,2\n"
    assert "attachment" in gen_dl.headers["content-disposition"]
    assert (
        await client.get(f"/api/v1/files/{gen_id}/content", headers=alice_hdr)
    ).status_code == 404

    # GET /files returns bare array scoped to caller.
    list_resp = await client.get("/api/v1/files", headers=hdr)
    assert list_resp.status_code == 200
    assert isinstance(list_resp.json(), list)
    for item in list_resp.json():
        assert "storage_path" not in item
    assert (await client.get("/api/v1/files", headers=alice_hdr)).json() == []

    # DELETE removes DB row and disk file.
    del_resp = await client.delete(f"/api/v1/files/{gen_id}", headers=hdr)
    assert del_resp.status_code == 204
    assert not gen_path.exists()
    assert (await client.get(f"/api/v1/files/{gen_id}", headers=hdr)).status_code == 404


async def test_attachments_vision_vs_non_vision_and_embedded_files(client):
    admin = await setup_admin(client)
    hdr = {"Authorization": f"Bearer {admin['access_token']}"}
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice@example.test", username="alice"
    )
    alice_hdr = {"Authorization": f"Bearer {alice['access_token']}"}

    prov = (
        await client.post(
            "/api/v1/providers",
            headers=hdr,
            json={"name": "OpenAI", "type": "openai", "api_key": "sk-file-test-1234"},
        )
    ).json()
    bot = (await client.get("/api/v1/bots", headers=hdr)).json()[0]
    await client.patch(
        f"/api/v1/bots/{bot['id']}",
        headers=hdr,
        json={"provider_id": prov["id"], "model_id": "gpt-4o"},
    )
    conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": bot["id"]})
    ).json()

    img = (
        await client.post(
            "/api/v1/files", headers=hdr, files={"file": ("cat.png", MIN_PNG, "image/png")}
        )
    ).json()
    txt = (
        await client.post(
            "/api/v1/files",
            headers=hdr,
            files={"file": ("info.txt", b"DOC-MARKER-9988", "text/plain")},
        )
    ).json()
    alice_file = (
        await client.post(
            "/api/v1/files",
            headers=alice_hdr,
            files={"file": ("secret.txt", b"ALICE-SECRET", "text/plain")},
        )
    ).json()

    # Attaching another user's file -> 404.
    foreign = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=hdr,
        json={"content": "steal", "file_ids": [alice_file["id"]]},
    )
    assert foreign.status_code == 404

    seen_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            seen_bodies.append(json.loads(request.content.decode("utf-8")))
            sse = (
                b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
                b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                b"data: [DONE]\n\n"
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse)
        return httpx.Response(404)

    set_transport_override(httpx.MockTransport(handler))

    # 1. Vision model (gpt-4o): receives image_url AND extracted text.
    r_vis = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=hdr,
        json={"content": "Analyze both", "file_ids": [img["id"], txt["id"]]},
    )
    assert r_vis.status_code == 200
    assert "event: notice" not in r_vis.text
    user_parts = seen_bodies[0]["messages"][1]["content"]
    assert any(p.get("type") == "image_url" for p in user_parts)
    assert any("DOC-MARKER-9988" in (p.get("text") or "") for p in user_parts)

    # Embedded files[] returned on GET /messages AND GET /files?conversation_id= bare array.
    msgs = (await client.get(f"/api/v1/conversations/{conv['id']}/messages", headers=hdr)).json()
    assert len(msgs[0]["files"]) == 2
    assert {f["id"] for f in msgs[0]["files"]} == {img["id"], txt["id"]}
    for f in msgs[0]["files"]:
        assert "storage_path" not in f
    conv_files = (
        await client.get(f"/api/v1/files?conversation_id={conv['id']}", headers=hdr)
    ).json()
    assert isinstance(conv_files, list)
    assert {f["id"] for f in conv_files} == {img["id"], txt["id"]}

    # 2. Non-vision model (gpt-3.5-turbo): omits image bytes AND emits SSE event: notice.
    await client.patch(
        f"/api/v1/conversations/{conv['id']}",
        headers=hdr,
        json={"model_id_override": "gpt-3.5-turbo"},
    )
    r_nonvis = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=hdr,
        json={"content": "Check again", "file_ids": [img["id"]]},
    )
    assert r_nonvis.status_code == 200
    assert "event: notice" in r_nonvis.text
    assert "does not support vision" in r_nonvis.text
    # Ensure no image_url part was sent to non-vision model.
    for m in seen_bodies[1]["messages"]:
        if isinstance(m.get("content"), list):
            assert all(p.get("type") != "image_url" for p in m["content"])
