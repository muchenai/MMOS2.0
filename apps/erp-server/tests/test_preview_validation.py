from io import BytesIO

import pytest
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject

from modules.integration.use_cases.file_previews import inspect_preview


@pytest.mark.parametrize("action", ["/JavaScript", "/Launch", "/SubmitForm", "/Rendition"])
def test_indirect_nested_pdf_actions_cannot_bypass_preview_screening(action):
    writer = PdfWriter()
    page = writer.add_blank_page(width=72, height=72)
    page[NameObject("/Annots")] = ArrayObject(
        [
            DictionaryObject(
                {
                    NameObject("/Subtype"): NameObject("/Link"),
                    NameObject("/A"): DictionaryObject(
                        {
                            NameObject("/S"): writer._add_object(NameObject(action)),
                            NameObject("/F"): TextStringObject("external-resource"),
                        }
                    ),
                }
            )
        ]
    )
    stream = BytesIO()
    writer.write(stream)
    data = stream.getvalue()
    _, info = inspect_preview(BytesIO(data), name="proof.pdf", size=len(data))
    assert info["preview_kind"] == "unsupported"


def test_encrypted_pdf_cannot_be_previewed():
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.encrypt("password")
    stream = BytesIO()
    writer.write(stream)
    data = stream.getvalue()
    _, info = inspect_preview(BytesIO(data), name="proof.pdf", size=len(data))
    assert info["preview_kind"] == "unsupported"


@pytest.mark.parametrize(
    "subtype", ["/RichMedia", "/Movie", "/Sound", "/3D", "/Screen", "/FileAttachment"]
)
def test_active_pdf_annotation_subtypes_are_not_previewed(subtype):
    writer = PdfWriter()
    page = writer.add_blank_page(width=72, height=72)
    page[NameObject("/Annots")] = ArrayObject(
        [
            DictionaryObject(
                {
                    NameObject("/Subtype"): writer._add_object(NameObject(subtype)),
                }
            )
        ]
    )
    stream = BytesIO()
    writer.write(stream)
    data = stream.getvalue()
    _, info = inspect_preview(BytesIO(data), name="proof.pdf", size=len(data))
    assert info["preview_kind"] == "unsupported"


@pytest.mark.parametrize("data", [b"", b"unsupported content"])
def test_unknown_preview_size_returns_observed_integer_for_unsupported_content(data):
    result, info = inspect_preview(BytesIO(data), name="unknown.bin", size=None)
    assert result == b""
    assert info["preview_kind"] == "unsupported"
    assert info["size"] == len(data)


def test_unknown_preview_size_can_validate_a_safe_image():
    from PIL import Image

    stream = BytesIO()
    Image.new("RGB", (2, 2), "white").save(stream, format="PNG")
    data = stream.getvalue()
    result, info = inspect_preview(BytesIO(data), name="unknown.bin", size=None)
    assert result == data
    assert info["content_type"] == "image/png"
    assert info["preview_kind"] == "image"
    assert info["size"] == len(data)


def test_unknown_preview_size_remains_bounded_when_content_is_too_large():
    limit = 20 * 1024 * 1024
    stream = BytesIO(bytes(limit + 1024))
    result, info = inspect_preview(stream, name="unknown.bin", size=None)
    assert result == b""
    assert info["preview_kind"] == "unsupported"
    assert info["size"] == limit + 1
    assert stream.tell() == limit + 1
