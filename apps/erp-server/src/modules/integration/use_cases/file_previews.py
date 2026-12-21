"""Bounded content inspection for private image and PDF previews."""

import warnings
from io import BytesIO

from django.http import FileResponse
from ninja.errors import HttpError
from PIL import Image
from pypdf import PdfReader
from pypdf.generic import IndirectObject

MAX_PREVIEW_SIZE = 20 * 1024 * 1024
IMAGE_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


def _pdf(data):
    reader = PdfReader(BytesIO(data), strict=True)
    if reader.is_encrypted or not reader.pages:
        raise ValueError("Encrypted or empty PDF")
    # Inspect nested dictionaries and compressed objects as well as the catalog.
    pending = [reader.trailer]
    for generation, objects in list(reader.xref.items()) + [(0, reader.xref_objStm)]:
        pending.extend(IndirectObject(i, generation, reader) for i in objects if i)
    seen = set()
    visited = 0
    forbidden = {
        "/JS",
        "/JavaScript",
        "/OpenAction",
        "/AA",
        "/EmbeddedFiles",
        "/EF",
        "/Launch",
        "/RichMedia",
        "/XFA",
        "/SubmitForm",
        "/ImportData",
    }
    active_actions = {
        "/JavaScript",
        "/Launch",
        "/GoToR",
        "/GoToE",
        "/SubmitForm",
        "/ImportData",
        "/Rendition",
        "/Movie",
        "/Sound",
    }
    active_subtypes = {"/RichMedia", "/Movie", "/Sound", "/3D", "/Screen", "/FileAttachment"}
    while pending:
        value = pending.pop()
        visited += 1
        if visited > 100000:
            raise ValueError("PDF object limit exceeded")
        if isinstance(value, IndirectObject):
            identity = (value.idnum, value.generation)
            if identity in seen:
                continue
            seen.add(identity)
            value = value.get_object()
        if isinstance(value, dict):
            action = value.get("/S")
            if isinstance(action, IndirectObject):
                action = action.get_object()
            subtype = value.get("/Subtype")
            if isinstance(subtype, IndirectObject):
                subtype = subtype.get_object()
            if (
                forbidden.intersection(value)
                or action in active_actions
                or subtype in active_subtypes
            ):
                raise ValueError("Active PDF")
            pending.extend(value.values())
        elif isinstance(value, (list, tuple)):
            pending.extend(value)


def inspect_preview(stream, *, name, size, pixel_limit=16000000):
    """Never trust names or stored MIME, including imported source attachments."""
    info = dict(
        name=name,
        content_type="application/octet-stream",
        size=size if size is not None else 0,
        preview_kind="unsupported",
    )
    if size is not None and size > MAX_PREVIEW_SIZE:
        return b"", info
    data = stream.read(MAX_PREVIEW_SIZE + 1)
    info["size"] = len(data)
    if not data or len(data) > MAX_PREVIEW_SIZE:
        return b"", info
    try:
        if data.startswith(b"%PDF-"):
            _pdf(data)
            info.update(content_type="application/pdf", preview_kind="pdf")
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(BytesIO(data)) as image:
                    content_type = IMAGE_TYPES.get(image.format)
                    if content_type is None or image.width * image.height > pixel_limit:
                        raise ValueError("Unsupported image")
                    image.verify()
                with Image.open(BytesIO(data)) as image:
                    image.load()
            info.update(content_type=content_type, preview_kind="image")
    except Exception:
        return b"", info
    return data, info


def preview_response(data, info):
    if info["preview_kind"] == "unsupported":
        raise HttpError(422, "该文件不支持在线预览，请下载查看")
    response = FileResponse(
        BytesIO(data), as_attachment=False, filename=info["name"], content_type=info["content_type"]
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response
