import base64
import json
from io import BytesIO
from zipfile import ZipFile, ZipInfo

import httpx
import pytest
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from modules.integration.work_experience_provider import (
    PaddleOCRClient,
    ResumeError,
    ResumeProvider,
    inspect_resume_metadata,
)

_PNG = b"\x89PNG\r\n\x1a\nsynthetic-image"


def _pdf(*, text=False, raw_text="Edited captions", mod_date=None):
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    if text:
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {
                        NameObject("/F1"): DictionaryObject(
                            {
                                NameObject("/Type"): NameObject("/Font"),
                                NameObject("/Subtype"): NameObject("/Type1"),
                                NameObject("/BaseFont"): NameObject("/Helvetica"),
                            }
                        )
                    }
                )
            }
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 14 Tf 20 150 Td ({raw_text}) Tj ET".encode("latin1"))
        page[NameObject("/Contents")] = stream
    if mod_date:
        writer.add_metadata({"/ModDate": mod_date})
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _docx():
    # The bytes become a parametrize ID. A fixed entry time keeps the ID identical in every
    # pytest-xdist worker; the default is the current time.
    output = BytesIO()
    with ZipFile(output, "w") as document:
        document.writestr(
            ZipInfo("word/document.xml", date_time=(2026, 1, 1, 0, 0, 0)),
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>编写审核指引</w:t></w:r></w:p></w:body></w:document>",
        )
    return output.getvalue()


def _provider(client):
    return ResumeProvider(
        client,
        "https://relay.invalid/v1",
        "fake-summary-key",
        "gemini-4-hydrogen",
        4,
        ocr=PaddleOCRClient(client, "https://ocr.invalid/ocr", "fake-ocr-key", 9),
    )


def _empty_experiences():
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": '{"experiences": []}'}, "finish_reason": "stop"}]
        },
    )


@pytest.mark.parametrize(
    ("name", "content", "expected"),
    [
        ("resume.txt", "熟悉电子表格".encode(), "熟悉电子表格"),
        ("resume.docx", _docx(), "编写审核指引"),
        ("resume.pdf", _pdf(text=True), "Edited captions"),
    ],
)
def test_documents_with_text_skip_ocr(name, content, expected):
    requests = []

    def handle(request):
        requests.append(str(request.url))
        payload = json.loads(request.content)
        assert request.headers["Authorization"] == "Bearer fake-summary-key"
        assert payload["model"] == "gemini-4-hydrogen"
        assert payload["messages"][1] == {"role": "user", "content": expected}
        assert all(isinstance(message["content"], str) for message in payload["messages"])
        return _empty_experiences()

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        provider = _provider(client)
        text = provider.read_text(name, content)
        assert text == expected
        assert provider.extract_facts(text) == []
    assert requests == ["https://relay.invalid/v1/chat/completions"]


@pytest.mark.parametrize(
    ("name", "content", "file_type"),
    [("resume.pdf", _pdf(), 0), ("resume.png", _PNG, 1)],
)
def test_scan_bytes_go_to_ocr_and_only_redacted_text_goes_to_summary(name, content, file_type):
    requests = []
    encoded = base64.b64encode(content).decode("ascii")
    expected = "审核短视频字幕\n[已隐藏]\n\n整理审核指引"

    def handle(request):
        requests.append(str(request.url))
        payload = json.loads(request.content)
        if request.url.host == "ocr.invalid":
            assert request.headers["Authorization"] == "Bearer fake-ocr-key"
            assert payload == {
                "file": encoded,
                "fileType": file_type,
                "visualize": False,
                "useDocOrientationClassify": False,
                "useDocUnwarping": False,
                "useTextlineOrientation": False,
            }
            return httpx.Response(
                200,
                json={
                    "errorCode": 0,
                    "result": {
                        "ocrResults": [
                            {
                                "prunedResult": {
                                    "rec_texts": ["审核短视频字幕", "example@sample.invalid"]
                                }
                            },
                            {"prunedResult": {"rec_texts": ["整理审核指引"]}},
                        ]
                    },
                },
            )
        assert request.headers["Authorization"] == "Bearer fake-summary-key"
        assert payload["messages"][1] == {"role": "user", "content": expected}
        assert all(isinstance(message["content"], str) for message in payload["messages"])
        assert encoded.encode() not in request.content and name.encode() not in request.content
        return _empty_experiences()

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        provider = _provider(client)
        text = provider.read_text(name, content)
        assert text == expected
        assert provider.extract_facts(text) == []
    assert requests == ["https://ocr.invalid/ocr", "https://relay.invalid/v1/chat/completions"]


def test_ocr_timeout_uses_a_retryable_error_code_without_provider_diagnostics():
    def timeout(request):
        assert request.url.host == "ocr.invalid"
        raise httpx.ReadTimeout("sensitive diagnostic")

    with (
        httpx.Client(transport=httpx.MockTransport(timeout)) as client,
        pytest.raises(ResumeError, match="^ocr_timeout$") as exc,
    ):
        _provider(client).read_text("resume.png", _PNG)
    assert exc.value.retryable


@pytest.mark.parametrize(
    "body", [{"errorCode": 17}, {"errorCode": 0, "result": {"ocrResults": []}}]
)
def test_invalid_ocr_response_is_retryable(body):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    with (
        httpx.Client(transport=transport) as client,
        pytest.raises(ResumeError, match="^ocr_invalid_response$") as exc,
    ):
        _provider(client).read_text("resume.png", _PNG)
    assert exc.value.retryable


def test_blank_summary_response_is_not_an_empty_experience():
    def blank(_):
        return httpx.Response(
            200, json={"choices": [{"message": {"content": " "}, "finish_reason": "stop"}]}
        )

    with (
        httpx.Client(transport=httpx.MockTransport(blank)) as client,
        pytest.raises(ResumeError, match="^summary_invalid_response$") as exc,
    ):
        _provider(client).extract_facts("原文")
    assert exc.value.retryable


@pytest.mark.parametrize(
    "raw_text",
    [
        "b3f4fb91ccc7ae601H173dW9FFRVwYq2Uv6ZWOKlnPHXPhZq3w~~ "
        "b3f4fb91ccc7ae601H173dW9FFRVwYq2Uv6ZWOKlnPHXPhZq3w~~",
        "/gid00009/gid00032/gid00039/gid00042 resume",
    ],
)
def test_boss_watermark_or_corrupt_gid_pdf_falls_back_to_ocr(raw_text):
    requests = []

    def handle(request):
        requests.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "errorCode": 0,
                "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["负责字幕审核"]}}]},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        text = _provider(client).read_text("boss.pdf", _pdf(text=True, raw_text=raw_text))
    assert text == "负责字幕审核"
    assert requests == ["https://ocr.invalid/ocr"]


def test_boss_watermark_is_stripped_from_direct_text():
    sample = "b3f4fb91ccc7ae601H173dW9FFRVwYq2Uv6ZWOKlnPHXPhZq3w~~ 负责字幕审核"
    with httpx.Client(transport=httpx.MockTransport(lambda _: _empty_experiences())) as client:
        assert _provider(client).read_text("resume.txt", sample.encode()) == "负责字幕审核"


def test_oversized_image_is_resized_before_ocr():
    large = Image.new("RGB", (2400, 3600), color="white")
    raw = BytesIO()
    large.save(raw, format="PNG")
    sent_sizes = []

    def handle(request):
        payload = json.loads(request.content)
        decoded = base64.b64decode(payload["file"])
        with Image.open(BytesIO(decoded)) as sent:
            sent_sizes.append(sent.size)
        return httpx.Response(
            200,
            json={
                "errorCode": 0,
                "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["审核短视频字幕"]}}]},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        text = _provider(client).read_text("huge.png", raw.getvalue())
    assert text == "审核短视频字幕"
    assert sent_sizes == [(1200, 1800)]


def test_inspect_resume_metadata_extracts_pdf_pages_and_date():
    meta = inspect_resume_metadata(
        "resume.pdf", _pdf(text=True, mod_date="D:20261109160630+08'00'")
    )
    assert meta == {"pages": 1, "doc_date": "20261109160630", "is_image": False}


def test_ocr_allows_internal_container_hostname_and_blocks_external_http():
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            json={
                "errorCode": 0,
                "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["ok"]}}]},
            },
        )
    )
    with httpx.Client(transport=transport) as client:
        assert (
            PaddleOCRClient(client, "http://mmos-ppocr:8080/ocr", "", 5).recognize(
                _PNG, is_pdf=False
            )
            == "ok"
        )
        for forbidden in ("http://192.168.1.10:8080/ocr", "http://ocr.example.com/ocr"):
            with pytest.raises(ResumeError, match="^ocr_not_configured$"):
                PaddleOCRClient(client, forbidden, "", 5).recognize(_PNG, is_pdf=False)
