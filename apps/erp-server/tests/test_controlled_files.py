from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from ninja.errors import HttpError
from PIL import Image
from tests.test_project_trials import _approved_trial

from modules.hr.models import Person
from modules.integration import services
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db
image_buffer = BytesIO()
Image.new("RGB", (2, 2), "white").save(image_buffer, format="PNG")
PNG = image_buffer.getvalue()


@pytest.fixture(autouse=True)
def local_files(settings, tmp_path):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def upload(client, project_id, data=PNG, name="proof.png"):
    return client.post(
        "/api/v1/integrations/files",
        {
            "project_id": project_id,
            "purpose": "EVIDENCE",
            "file": SimpleUploadedFile(name, data, content_type="image/png"),
        },
    )


def authorize_profit_format_client(client):
    """Only format-validation actors receive an explicit quotation exception."""
    from django.contrib.auth.models import Permission

    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=("view_quotation", "change_quotation"),
        )
    )


def test_upload_download_is_session_protected_and_hides_storage_key():
    _pmo, pm, project, _trial = _approved_trial()
    response = upload(pm, project.pk)
    assert response.status_code == 200, response.content
    assert "storage_key" not in response.json()
    file_id = response.json()["file_id"]
    downloaded = pm.get(f"/api/v1/integrations/files/{file_id}/download")
    assert downloaded.status_code == 200
    assert b"".join(downloaded.streaming_content) == PNG
    assert downloaded["Content-Disposition"].startswith("attachment;")
    assert downloaded["Cache-Control"] == "private, no-store"
    assert downloaded["X-Content-Type-Options"] == "nosniff"
    from django.test import Client

    assert Client().get(f"/api/v1/integrations/files/{file_id}/download").status_code == 401


def test_malformed_disguised_and_oversized_uploads_leave_no_ready_file():
    _pmo, pm, project, _trial = _approved_trial()
    for data, name in [
        (b"not image", "proof.png"),
        (PNG[:30], "proof.png"),
        (PNG, "proof.pdf"),
        (PNG + bytes(2 * 1024 * 1024), "proof.png"),
    ]:
        response = upload(pm, project.pk, data, name)
        assert response.status_code == 422, response.content
    assert not FileObject.objects.filter(status="READY").exists()


def test_cross_project_reference_and_reassigned_pm_rejected():
    _pmo, pm, project, _trial = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    response = upload(pm, project.pk)
    assert response.status_code == 200, response.content
    file_id = response.json()["file_id"]
    with pytest.raises(HttpError):
        services.validate_file_reference(
            actor, file_id, project_id=project.pk + 1, purpose="EVIDENCE"
        )
    project.pm = Person.objects.create(employee_no="REPLACEMENT", name="新PM")
    project.save(update_fields=["pm"])
    assert pm.get(f"/api/v1/integrations/files/{file_id}/download").status_code in {403, 404}
    assert upload(pm, project.pk).status_code in {403, 404}
    with pytest.raises((Http404, PermissionError)):
        services.validate_file_reference(actor, file_id, project_id=project.pk, purpose="EVIDENCE")


def test_database_failure_cleans_saved_object(monkeypatch, settings):
    _pmo, pm, project, _trial = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])

    def fail(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(FileObject.objects, "create", fail)
    with pytest.raises(RuntimeError):
        services.upload_file(actor, project.pk, "EVIDENCE", SimpleUploadedFile("proof.png", PNG))
    assert not list(settings.MEDIA_ROOT.rglob("*.png"))


def test_documents_cannot_be_used_as_required_screenshots():
    from pypdf import PdfWriter

    buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(buffer)
    _pmo, pm, project, _trial = _approved_trial()
    assert upload(pm, project.pk, buffer.getvalue(), "proof.pdf").status_code == 422


def test_storage_failure_does_not_create_ready_file(monkeypatch):
    from django.core.files.storage import default_storage

    _pmo, pm, project, _trial = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])

    def fail(*args, **kwargs):
        raise OSError("storage unavailable")

    monkeypatch.setattr(default_storage, "save", fail)
    with pytest.raises(OSError):
        services.upload_file(actor, project.pk, "EVIDENCE", SimpleUploadedFile("proof.png", PNG))
    assert not FileObject.objects.filter(status="READY").exists()


def test_upload_rejects_missing_csrf_for_authenticated_session():
    from django.test import Client

    _pmo, pm, project, _trial = _approved_trial()
    strict = Client(enforce_csrf_checks=True)
    strict.cookies = pm.cookies
    assert upload(strict, project.pk).status_code == 403


@pytest.mark.parametrize("format,extension", [("JPEG", ".jpg"), ("WEBP", ".webp")])
def test_supported_images_decode_and_download(format, extension):
    buffer = BytesIO()
    Image.new("RGB", (2, 2), "white").save(buffer, format=format)
    _pmo, pm, project, _trial = _approved_trial()
    response = upload(pm, project.pk, buffer.getvalue(), "proof" + extension)
    assert response.status_code == 200, response.content


def test_valid_pdf_document_uses_protected_download():
    from pypdf import PdfWriter

    buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(buffer)
    _pmo, pm, project, _trial = _approved_trial()
    response = pm.post(
        "/api/v1/integrations/files",
        {
            "project_id": project.pk,
            "purpose": "ACCEPTANCE",
            "file": SimpleUploadedFile("acceptance.pdf", buffer.getvalue()),
        },
    )
    assert response.status_code == 200, response.content


@pytest.mark.parametrize(
    "extension,main,content_type",
    [
        (
            ".docx",
            "word/document.xml",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
        ),
        (
            ".xlsx",
            "xl/workbook.xml",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
        ),
    ],
)
def test_office_packages_allow_hyperlinks_but_reject_macros(extension, main, content_type):
    from zipfile import ZipFile

    _pmo, pm, project, _trial = _approved_trial()
    authorize_profit_format_client(pm)

    def document(macro=False):
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr(
                "[Content_Types].xml",
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                f'<Override PartName="/{main}" ContentType="{content_type}"/></Types>',
            )
            root = (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>'
                if extension == ".docx"
                else '<s:workbook xmlns:s="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><s:sheets/></s:workbook>'
            )
            archive.writestr(main, root)
            archive.writestr(
                "_rels/.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                f'officeDocument/2006/relationships/officeDocument" Target="{main}"/>'
                '<Relationship Id="rId2" TargetMode="External" Type="http://schemas.'
                'openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
                'Target="https://example.com"/></Relationships>',
            )
            if macro:
                archive.writestr("word/vbaProject.bin", b"macro")
        return buffer.getvalue()

    for macro, expected in [(False, 200), (True, 422)]:
        response = pm.post(
            "/api/v1/integrations/files",
            {
                "project_id": project.pk,
                "purpose": "PROFIT",
                "file": SimpleUploadedFile("profit" + extension, document(macro)),
            },
        )
        assert response.status_code == expected, response.content


@pytest.mark.parametrize(
    "main_xml,relationship",
    [
        ("<document/>", "valid"),
        ("valid", "missing"),
        ("valid", "wrong_target"),
        ("valid", "wrong_type"),
    ],
)
def test_disguised_xlsx_main_document_or_relationship_rejected(main_xml, relationship):
    from zipfile import ZipFile

    _pmo, pm, project, _trial = _approved_trial()
    authorize_profit_format_client(pm)
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.'
            'openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>',
        )
        archive.writestr(
            "xl/workbook.xml",
            '<s:workbook xmlns:s="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><s:sheets/></s:workbook>'
            if main_xml == "valid"
            else main_xml,
        )
        if relationship != "missing":
            target = "other.xml" if relationship == "wrong_target" else "xl/workbook.xml"
            kind = "hyperlink" if relationship == "wrong_type" else "officeDocument"
            archive.writestr(
                "_rels/.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                + f'officeDocument/2006/relationships/{kind}" Target="{target}"/></Relationships>',
            )
    response = pm.post(
        "/api/v1/integrations/files",
        {
            "project_id": project.pk,
            "purpose": "PROFIT",
            "file": SimpleUploadedFile("profit.xlsx", buffer.getvalue()),
        },
    )
    assert response.status_code == 422, response.content
