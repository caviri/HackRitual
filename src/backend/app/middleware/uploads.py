"""Bound multipart input before Starlette spools it and serve public derivatives only."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image
from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.services.csv_import import MAX_FILE_BYTES as CSV_LIMIT
from app.utils.files import is_public_image, storage_path

IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
PORTRAIT_LIMIT = 4 * 1024 * 1024
IMAGE_LIMIT = 6 * 1024 * 1024
ATTACHMENT_LIMIT = 10 * 1024 * 1024
WASM_LIMIT = 10 * 1024 * 1024
_LIMITS = {
    "/api/uploads": IMAGE_LIMIT,
    "/api/me/portrait": PORTRAIT_LIMIT,
    "/api/admin/users/import-csv": CSV_LIMIT,
    "/api/admin/scoring/upload-wasm": WASM_LIMIT,
}


class UploadLimitMiddleware:
    """Cap the whole multipart envelope, including requests without Content-Length."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("POST", "PATCH"):
            return await self.app(scope, receive, send)
        path = scope["path"].rstrip("/")
        if path not in _LIMITS and not path.endswith("/files"):
            return await self.app(scope, receive, send)
        limit = _LIMITS.get(path, ATTACHMENT_LIMIT) + 64 * 1024  # multipart headers and fields
        too_large = 422 if path == "/api/admin/users/import-csv" else 413
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                # Starlette closes all open spool files on MultiPartException.
                raise MultiPartException("upload exceeds the request limit")
            return message

        async def limited_send(message: Message) -> None:
            if received > limit and message["type"] == "http.response.start":
                message["status"] = too_large
            await send(message)

        await self.app(scope, limited_receive, limited_send)


class PublicImages(StaticFiles):
    """Fail closed on an old mixed volume, including during migration."""

    def lookup_path(self, path: str):
        # Portraits use a dedicated route which checks the current permission.
        if path.replace("\\", "/").lower().startswith("portraits/") or not is_public_image(path):
            return "", None
        try:
            storage_path(Path(self.directory), path)
        except ValueError:
            return "", None
        return super().lookup_path(path)


def storage_full_response(_request, _exc) -> JSONResponse:
    return JSONResponse({"detail": "insufficient space to store this file"}, status_code=507)


def read_upload(
    file: UploadFile,
    limit: int,
    allowed: set[str] | dict[str, str],
    *,
    invalid_size: int = 413,
) -> bytes:
    """Read at most the cap plus one byte from Starlette's spooled file."""
    if file.content_type not in allowed:
        raise HTTPException(415, "unsupported upload type")
    data = file.file.read(limit + 1)
    if not data:
        raise HTTPException(422 if invalid_size == 422 else 400, "empty file")
    if len(data) > limit:
        raise HTTPException(invalid_size, f"file exceeds {limit} bytes")
    return data


def validate_contents(data: bytes, mime_type: str) -> None:
    """Check the actual payload. Keep ZIPs opaque and bound decoded image memory."""
    try:
        if mime_type in IMAGE_TYPES:
            with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP", "GIF")) as image:
                if image.get_format_mimetype() != mime_type:
                    raise ValueError
                if (
                    image.width * image.height > 16_000_000
                    or max(image.size) > min(image.size) * 1024
                ):
                    raise HTTPException(413, "image dimensions exceed the processing limit")
                image.load()
        elif mime_type == "application/json":
            json.loads(data.decode("utf-8-sig"))
        elif mime_type == "application/zip":
            if not data.startswith(b"PK") or not zipfile.is_zipfile(io.BytesIO(data)):
                raise ValueError
        elif mime_type == "application/pdf":
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
                raise ValueError
        elif mime_type.startswith("text/"):
            if "\0" in data.decode("utf-8-sig"):
                raise ValueError
        else:
            raise ValueError
    except (ValueError, OSError, SyntaxError, RecursionError, Image.DecompressionBombError) as exc:
        raise HTTPException(415, "file contents do not match the declared type") from exc
