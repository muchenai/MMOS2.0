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
    from modules.integration.use_cases import file_uploads

    _pmo, pm, project, _trial = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])

    def fail(*args, **kwargs):
        raise OSError("storage unavailable")

    monkeypatch.setattr(file_uploads, "save_owned_upload", fail)
    with pytest.raises(OSError):
        services.upload_file(actor, project.pk, "EVIDENCE", SimpleUploadedFile("proof.png", PNG))
    assert not FileObject.objects.filter(status="READY").exists()


def test_new_project_file_captures_local_and_reads_when_default_changes(monkeypatch, settings):
    from django.core.files.storage import default_storage

    _pmo, pm, project, _trial = _approved_trial()
    response = upload(pm, project.pk)
    row = FileObject.objects.get(pk=response.json()["file_id"])
    assert row.storage_backend == "LOCAL"
    assert row.storage_location == {}
    assert row.owner_kind == "PROJECT"
    monkeypatch.setattr(default_storage, "exists", lambda *a: pytest.fail("default used"))
    downloaded = pm.get(f"/api/v1/integrations/files/{row.pk}/download")
    assert b"".join(downloaded.streaming_content) == PNG
    assert downloaded.status_code == 200


def test_owned_cost_file_requires_authorization_hook_before_io(monkeypatch):
    from django.core.exceptions import PermissionDenied

    from modules.integration.use_cases import controlled_files, file_uploads
    from modules.payroll import services as payroll

    actor = get_user_model().objects.create_user(username="owned-denied")
    monkeypatch.delattr(payroll, "position_cost_import_file_access", raising=False)
    monkeypatch.setattr(
        file_uploads, "save_owned_upload", lambda *a: pytest.fail("unauthorized I/O")
    )
    with pytest.raises(PermissionDenied):
        controlled_files.store_owned_file(
            actor,
            owner_kind="POSITION_COST_IMPORT",
            owner_reference="5d180cb0-5af7-4ec8-8550-bb137b9b8167",
            purpose="POSITION_COST_IMPORT_SOURCE",
            data=b"a,b\n1,2\n",
            original_name="source.csv",
            content_type="text/csv",
        )
    assert not FileObject.objects.filter(status="READY").exists()


def test_owned_file_reauthorizes_and_cleans_unpublished_upload(monkeypatch, settings):
    from modules.integration.use_cases import controlled_files
    from modules.payroll import services as payroll

    actor = get_user_model().objects.create_user(username="owned-recheck")
    calls = []

    def authorize(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 2:
            raise PermissionError("revoked")

    monkeypatch.setattr(payroll, "position_cost_import_file_access", authorize, raising=False)
    with pytest.raises(PermissionError):
        controlled_files.store_owned_file(
            actor,
            owner_kind="POSITION_COST_IMPORT",
            owner_reference="5d180cb0-5af7-4ec8-8550-bb137b9b8167",
            purpose="POSITION_COST_IMPORT_SOURCE",
            data=b"a,b\n1,2\n",
            original_name="source.csv",
            content_type="text/csv",
        )
    assert len(calls) == 2
    assert not list(settings.MEDIA_ROOT.rglob("*.csv"))
    assert not FileObject.objects.filter(status="READY").exists()


def test_owned_cost_file_download_uses_current_owner_authorization(monkeypatch):
    from modules.integration.use_cases import controlled_files
    from modules.payroll import services as payroll

    actor = get_user_model().objects.create_user(username="owned-authorized")
    monkeypatch.setattr(
        payroll, "position_cost_import_file_access", lambda *a, **kw: None, raising=False
    )
    original = b"a,b\n1,2\n"
    row = controlled_files.store_owned_file(
        actor,
        owner_kind="POSITION_COST_IMPORT",
        owner_reference="5d180cb0-5af7-4ec8-8550-bb137b9b8167",
        purpose="POSITION_COST_IMPORT_CONTENT",
        data=original,
        original_name="source.csv",
        content_type="text/csv",
    )
    assert row.project_id is None
    assert row.owner_reference == "5d180cb0-5af7-4ec8-8550-bb137b9b8167"
    response = controlled_files.download_file(actor, row.pk)
    assert b"".join(response.streaming_content) == original

    def deny(*args, **kwargs):
        raise PermissionError("revoked")

    monkeypatch.setattr(payroll, "position_cost_import_file_access", deny)
    with pytest.raises(PermissionError):
        controlled_files.download_file(actor, row.pk)
    response.close()


def test_output_file_inspection_uses_registered_location(monkeypatch, settings):
    from django.core.files.storage import default_storage

    _pmo, pm, project, _trial = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    contents = "工号,日期\n0001,2026-11-05\n".encode()
    row = services.upload_file(
        actor, project.pk, "OUTPUT", SimpleUploadedFile("output.csv", contents)
    )
    monkeypatch.setattr(default_storage, "open", lambda *a: pytest.fail("default used"))
    snapshot = services.inspect_project_output_file("wrong-key", "output.csv", file_id=row.pk)
    assert snapshot.rows[0].values["工号"] == "0001"


def test_failed_cleanup_is_durable_and_celery_retries_only_owned_files(monkeypatch, settings):
    from modules.integration import tasks
    from modules.integration.use_cases import controlled_files, file_uploads
    from modules.payroll import services as payroll

    actor = get_user_model().objects.create_user(username="cleanup-owner")
    calls = 0

    def authorize(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise PermissionError("revoked")

    class Unavailable:
        def delete(self, key):
            raise OSError("fake sensitive backend exception")

    monkeypatch.setattr(payroll, "position_cost_import_file_access", authorize, raising=False)
    with monkeypatch.context() as outage:
        outage.setattr(file_uploads, "get_file_storage", lambda row: Unavailable())
        with pytest.raises(PermissionError):
            controlled_files.store_owned_file(
                actor,
                owner_kind="POSITION_COST_IMPORT",
                owner_reference="5d180cb0-5af7-4ec8-8550-bb137b9b8167",
                purpose="POSITION_COST_IMPORT_CONTENT",
                data=b"a,b\n1,2\n",
                original_name="source.csv",
                content_type="text/csv",
            )
    pending = FileObject.objects.get(status="UPLOAD_CLEANUP_PENDING")
    assert pending.details["cleanup_attempts"] == 1
    assert "sensitive" not in str(pending.details)
    assert list(settings.MEDIA_ROOT.rglob("*.csv"))
    legacy = FileObject.objects.create(
        status="UPLOAD_CLEANUP_PENDING",
        storage_key="legacy.txt",
        details={"cleanup_attempts": 1},
    )
    assert tasks.cleanup_unpublished_files_task() == {"deleted": 1, "failed": 0}
    assert FileObject.objects.filter(pk=pending.pk, status="UPLOAD_CLEANED").exists()
    assert FileObject.objects.filter(pk=legacy.pk).exists()
    assert not list(settings.MEDIA_ROOT.rglob("*.csv"))


def test_cleanup_exhaustion_retains_marker_for_operator(monkeypatch, settings):
    from uuid import uuid4

    from django.utils import timezone

    from modules.integration.use_cases import controlled_files, file_uploads

    token = uuid4().hex
    actor = get_user_model().objects.create_user(username="cleanup-exhaustion")
    row = FileObject.objects.create(
        status="UPLOAD_CLEANUP_PENDING",
        storage_backend="LOCAL",
        storage_key=f"controlled/{token}.csv",
        original_name="owned.csv",
        uploader=actor,
        checksum="a" * 64,
        size=1,
        details={
            "cleanup_attempts": 4,
            "upload_token": token,
            "upload_expires_at": timezone.now().isoformat(),
        },
    )

    class BrokenStorage:
        def delete(self, key):
            raise OSError("unavailable")

    monkeypatch.setattr(file_uploads, "get_file_storage", lambda row: BrokenStorage())
    result = controlled_files.cleanup_unpublished_files()
    assert result == {"deleted": 0, "failed": 1}
    row.refresh_from_db()
    assert row.details["cleanup_attempts"] == 5
    assert controlled_files.cleanup_unpublished_files() == {"deleted": 0, "failed": 0}


def test_owned_tos_file_roundtrip_preserves_id_location_and_has_no_missing_fallback(
    monkeypatch,
    settings,
):
    from django.core.files.base import ContentFile
    from django.core.files.storage import FileSystemStorage, default_storage

    from modules.integration.storage import TOSStorage
    from modules.integration.tests.test_storage import FakeTOSClient
    from modules.integration.use_cases import controlled_files
    from modules.payroll import services as payroll

    actor = get_user_model().objects.create_user(username="owned-tos")
    monkeypatch.setattr(
        payroll, "position_cost_import_file_access", lambda *a, **kw: None, raising=False
    )
    client = FakeTOSClient()
    storage = TOSStorage(
        endpoint="old-endpoint",
        region="old-region",
        bucket_name="old-bucket",
        key_prefix="old-prefix",
    )
    monkeypatch.setattr(TOSStorage, "client", client)
    monkeypatch.setattr(default_storage, "_wrapped", storage)
    original = b"a,b\r\n1,2\r\n"
    row = controlled_files.store_owned_file(
        actor,
        owner_kind="POSITION_COST_IMPORT",
        owner_reference="5d180cb0-5af7-4ec8-8550-bb137b9b8167",
        purpose="POSITION_COST_IMPORT_SOURCE",
        data=original,
        original_name="source.csv",
        content_type="text/csv",
    )
    original_id = row.pk
    settings.TOS_BUCKET_NAME = "new-bucket"
    settings.TOS_KEY_PREFIX = "new-prefix"
    monkeypatch.setattr(default_storage, "_wrapped", FileSystemStorage())
    response = controlled_files.download_file(actor, row.pk)
    assert b"".join(response.streaming_content) == original
    row.refresh_from_db()
    assert row.pk == original_id
    assert row.storage_backend == "TOS"
    assert row.storage_location["bucket_name"] == "old-bucket"
    storage.delete(row.storage_key)
    default_storage.save(row.storage_key, ContentFile(b"wrong-local-fallback"))
    with pytest.raises(HttpError) as missing:
        controlled_files.download_file(actor, row.pk)
    assert missing.value.status_code == 404
    response.close()


def test_tos_upload_outage_never_creates_ready_or_local_fallback(monkeypatch, settings):
    from django.core.files.storage import default_storage

    from modules.integration.storage import TOSStorage
    from modules.integration.tests.test_storage import FakeTOSClient
    from modules.integration.use_cases import controlled_files
    from modules.payroll import services as payroll

    actor = get_user_model().objects.create_user(username="tos-outage")
    monkeypatch.setattr(
        payroll, "position_cost_import_file_access", lambda *a, **kw: None, raising=False
    )

    class Outage(FakeTOSClient):
        def put_object(self, *args, **kwargs):
            raise OSError("TOS unavailable")

    monkeypatch.setattr(TOSStorage, "client", Outage())
    monkeypatch.setattr(
        default_storage,
        "_wrapped",
        TOSStorage(
            endpoint="test-endpoint",
            region="test-region",
            bucket_name="test-bucket",
            key_prefix="test-prefix",
        ),
    )
    with pytest.raises(OSError, match="TOS unavailable"):
        controlled_files.store_owned_file(
            actor,
            owner_kind="POSITION_COST_IMPORT",
            owner_reference="5d180cb0-5af7-4ec8-8550-bb137b9b8167",
            purpose="POSITION_COST_IMPORT_SOURCE",
            data=b"a,b\n1,2\n",
            original_name="source.csv",
            content_type="text/csv",
        )
    assert not FileObject.objects.filter(status="READY").exists()
    assert not list(settings.MEDIA_ROOT.rglob("*"))


@pytest.mark.parametrize("change", ["status", "checksum", "location", "expired", "wrong_actor"])
def test_prepared_reference_rejects_changed_or_expired_proof_without_io(monkeypatch, change):
    from django.db import transaction

    from modules.integration.use_cases import controlled_files

    pmo, _pm, project, _trial = _approved_trial()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    row = services.upload_file(actor, project.pk, "SIGNING", SimpleUploadedFile("signing.png", PNG))
    proof = services.prepare_file_reference(actor, row.pk, project_id=project.pk, purpose="SIGNING")
    if change == "status":
        FileObject.objects.filter(pk=row.pk).update(status="ACTIVE")
    if change == "checksum":
        FileObject.objects.filter(pk=row.pk).update(checksum="f" * 64)
    if change == "location":
        FileObject.objects.filter(pk=row.pk).update(storage_backend="TOS", storage_location={})
    if change == "expired":
        monkeypatch.setattr(controlled_files, "monotonic", lambda: proof.expires_at + 1)
    if change == "wrong_actor":
        from dataclasses import replace

        proof = replace(proof, actor_id=actor.pk + 1)
    monkeypatch.setattr(
        controlled_files, "get_file_storage", lambda *a: pytest.fail("invalid proof re-probed")
    )
    with transaction.atomic(), pytest.raises(HttpError) as invalid:
        services.validate_file_reference(
            actor,
            row.pk,
            project_id=project.pk,
            purpose="SIGNING",
            prepared=proof,
        )
    assert invalid.value.status_code == 409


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
