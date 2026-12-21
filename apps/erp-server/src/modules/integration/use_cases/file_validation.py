"""Decode allowed files; fail closed on malformed or active document content."""

import csv
import warnings
from io import BytesIO, StringIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from ninja.errors import HttpError
from PIL import Image
from pypdf import PdfReader
from pypdf.generic import IndirectObject

TYPES = {
    ".csv": ("text/csv", 20 * 1024 * 1024),
    ".png": ("image/png", 2 * 1024 * 1024),
    ".jpg": ("image/jpeg", 2 * 1024 * 1024),
    ".jpeg": ("image/jpeg", 2 * 1024 * 1024),
    ".webp": ("image/webp", 2 * 1024 * 1024),
    ".pdf": ("application/pdf", 20 * 1024 * 1024),
    ".xlsx": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        20 * 1024 * 1024,
    ),
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        20 * 1024 * 1024,
    ),
}


def _office(data, extension, *, allow_external_relationships=False):
    main = "word/document.xml" if extension == ".docx" else "xl/workbook.xml"
    expected = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
        if extension == ".docx"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
    )
    main_tag = (
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document"
        if extension == ".docx"
        else "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}workbook"
    )
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if (
            len(entries) > 2000
            or len(names) != len(set(names))
            or sum(entry.file_size for entry in entries) > 80 * 1024 * 1024
        ):
            raise ValueError("Invalid archive")
        if main not in names or "[Content_Types].xml" not in names or "_rels/.rels" not in names:
            raise ValueError("Missing OOXML package")
        for entry in entries:
            name = entry.filename
            if (
                entry.flag_bits & 1
                or name.startswith(("/", "\\"))
                or ".." in name.split("/")
                or "\\" in name
            ):
                raise ValueError("Invalid archive entry")
            if any(part in name.lower() for part in ("vbaproject", "embeddings/", "activex/")):
                raise ValueError("Active document")
            content = archive.read(entry)
            if name.endswith((".xml", ".rels")):
                if any(
                    mark in content.replace(b"\0", b"").upper()
                    for mark in (b"<!DOCTYPE", b"<!ENTITY")
                ):
                    raise ValueError("Unsafe XML")
                root = ElementTree.fromstring(content)
                if (
                    not allow_external_relationships
                    and name.endswith(".rels")
                    and any(
                        node.attrib.get("TargetMode") == "External"
                        and not node.attrib.get("Type", "").endswith("/hyperlink")
                        for node in root
                    )
                ):
                    raise ValueError("External document relationship")
        types = ElementTree.fromstring(archive.read("[Content_Types].xml"))
        if types.tag != "{http://schemas.openxmlformats.org/package/2006/content-types}Types":
            raise ValueError("Invalid content types")
        if not any(
            node.attrib.get("PartName") == "/" + main and node.attrib.get("ContentType") == expected
            for node in types
        ):
            raise ValueError("Wrong document type")
        if ElementTree.fromstring(archive.read(main)).tag != main_tag:
            raise ValueError("Wrong main document root")
        relationships = ElementTree.fromstring(archive.read("_rels/.rels"))
        namespace = "http://schemas.openxmlformats.org/package/2006/relationships"
        if relationships.tag != f"{{{namespace}}}Relationships":
            raise ValueError("Invalid root relationships")
        main_relationships = [
            node
            for node in relationships
            if node.tag == f"{{{namespace}}}Relationship"
            and node.attrib.get("Type")
            == "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
        ]
        if (
            len(main_relationships) != 1
            or main_relationships[0].attrib.get("Target") not in {main, "/" + main}
            or main_relationships[0].attrib.get("TargetMode", "Internal") != "Internal"
        ):
            raise ValueError("Invalid main document relationship")


def validate_upload(upload, *, requirement=False):
    extension = Path(upload.name).suffix.lower()
    types = TYPES
    if requirement:
        types = {**TYPES, ".txt": ("text/plain", 20 * 1024 * 1024)}
    if extension not in types:
        raise HttpError(422, "不支持的文件类型")
    content_type, limit = types[extension]
    if requirement and content_type.startswith("image/"):
        limit = 10 * 1024 * 1024
    data = upload.read(limit + 1)
    if not data or len(data) > limit:
        raise HttpError(422, "文件为空或超过大小限制")
    try:
        if content_type.startswith("image/"):
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(BytesIO(data)) as image:
                    if image.format != {
                        "image/png": "PNG",
                        "image/jpeg": "JPEG",
                        "image/webp": "WEBP",
                    }[content_type] or image.width * image.height > (
                        32000000 if requirement else 16000000
                    ):
                        raise ValueError("Wrong image type")
                    image.verify()
                with Image.open(BytesIO(data)) as image:
                    image.load()
        elif extension == ".txt":
            if "\x00" in data.decode("utf-8-sig"):
                raise ValueError("Invalid text")
        elif extension == ".csv":
            text = data.decode("utf-8-sig")
            if "\x00" in text:
                raise ValueError("Invalid CSV")
            rows = list(csv.reader(StringIO(text), strict=True))
            if not rows or any(
                value.lstrip().startswith(("=", "+", "@", "-") if requirement else ("=", "+", "@"))
                for row in rows
                for value in row
            ):
                raise ValueError("Active CSV")
        elif extension == ".pdf":
            if requirement:
                from .file_previews import _pdf

                _pdf(data)
                return data, content_type, extension
            reader = PdfReader(BytesIO(data), strict=True)
            if reader.is_encrypted or not reader.pages:
                raise ValueError("Encrypted or empty PDF")
            # Traverse objects, not just bytes: compressed scripts must be rejected too.
            indexed_objects = list(reader.xref.items()) + [(0, reader.xref_objStm)]
            for generation, objects in indexed_objects:
                for object_id in objects:
                    if object_id:
                        value = reader.get_object(IndirectObject(object_id, generation, reader))
                        if isinstance(value, dict) and any(
                            key in value
                            for key in (
                                "/JS",
                                "/JavaScript",
                                "/OpenAction",
                                "/AA",
                                "/EmbeddedFiles",
                                "/Launch",
                            )
                        ):
                            raise ValueError("Active PDF")
        else:
            _office(data, extension)
    except Exception:
        raise HttpError(422, "文件内容损坏或类型不符") from None
    return data, content_type, extension
