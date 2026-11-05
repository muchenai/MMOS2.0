from io import BytesIO

import pytest
from django.test import Client
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, TextStringObject
from tests import test_controlled_files as baseline
from tests.test_controlled_files import PNG, upload
from tests.test_project_trials import _approved_trial

from modules.hr.models import Person
from modules.integration.models import FileObject
from modules.integration.use_cases.file_locations import get_file_storage

local_files = baseline.local_files

pytestmark = pytest.mark.django_db


def pdf(active=False):
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    if active:
        # Inline nested dictionary: scanning only top-level indirect objects misses this.
        writer._root_object[NameObject("/OpenAction")] = DictionaryObject(
            {
                NameObject("/S"): NameObject("/JavaScript"),
                NameObject("/JS"): TextStringObject("app.alert(1)"),
            }
        )
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


def replace_content(row, data, *, name=None):
    storage = get_file_storage(row)
    with storage.open(row.storage_key, "wb") as stream:
        stream.write(data)
    row.size = len(data)
    if name:
        row.original_name = name
    row.save()


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP", "PDF"])
def test_preview_sniffs_safe_content_and_info_exposes_only_public_metadata(kind):
    _, pm, project, _ = _approved_trial()
    file_id = upload(pm, project.pk).json()["file_id"]
    row = FileObject.objects.get(pk=file_id)
    if kind == "PDF":
        data, mime, preview_kind = pdf(), "application/pdf", "pdf"
    else:
        stream = BytesIO()
        Image.new("RGB", (2, 2), "white").save(stream, format=kind)
        data = stream.getvalue()
        mime = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[kind]
        preview_kind = "image"
    replace_content(row, data)
    base = f"/api/v1/integrations/files/{file_id}"
    info = pm.get(base + "/info")
    assert info.status_code == 200, info.content
    assert info.json() == dict(
        name="proof.png", content_type=mime, size=len(data), preview_kind=preview_kind
    )
    assert info["Cache-Control"] == "private, no-store"
    response = pm.get(base + "/preview")
    assert response.status_code == 200, getattr(response, "content", "")
    assert response["Content-Type"] == mime
    assert response["Content-Disposition"].startswith("inline;")
    assert response["Cache-Control"] == "private, no-store"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in response["Content-Security-Policy"]
    assert b"".join(response.streaming_content) == data
    response.close()


@pytest.mark.parametrize(
    "data",
    [b'<svg onload="alert(1)"/>', b"<html>active</html>", PNG[:30], b"%PDF-1.7 broken", pdf(True)],
)
def test_preview_rejects_untrusted_content_and_preserves_download(data):
    _, pm, project, _ = _approved_trial()
    row = FileObject.objects.get(pk=upload(pm, project.pk).json()["file_id"])
    replace_content(row, data)
    base = f"/api/v1/integrations/files/{row.pk}"
    info = pm.get(base + "/info")
    assert info.status_code == 200
    assert info.json()["preview_kind"] == "unsupported"
    assert pm.get(base + "/preview").status_code == 422
    downloaded = pm.get(base + "/download")
    assert b"".join(downloaded.streaming_content) == data
    downloaded.close()


@pytest.mark.parametrize("suffix", ["info", "preview"])
def test_preview_and_info_recheck_session_and_project_scope_before_storage(suffix, monkeypatch):
    from modules.integration.use_cases import controlled_files

    _, pm, project, _ = _approved_trial()
    row = FileObject.objects.get(pk=upload(pm, project.pk).json()["file_id"])
    url = f"/api/v1/integrations/files/{row.pk}/{suffix}"
    assert Client().get(url).status_code == 401
    project.pm = Person.objects.create(employee_no="preview-reassigned", name="New PM")
    project.save(update_fields=["pm"])
    monkeypatch.setattr(
        controlled_files, "get_file_storage", lambda *a: pytest.fail("unauthorized IO")
    )
    assert pm.get(url).status_code in {403, 404}


def test_preview_size_limit_cannot_be_bypassed_by_metadata():
    _, pm, project, _ = _approved_trial()
    row = FileObject.objects.get(pk=upload(pm, project.pk).json()["file_id"])
    replace_content(row, PNG + bytes(20 * 1024 * 1024))
    FileObject.objects.filter(pk=row.pk).update(size=1)
    base = f"/api/v1/integrations/files/{row.pk}"
    assert pm.get(base + "/info").json()["preview_kind"] == "unsupported"
    assert pm.get(base + "/preview").status_code == 422


@pytest.mark.parametrize("suffix", ["info", "preview"])
def test_preview_rechecks_file_identity_after_storage_read(suffix, monkeypatch):
    from modules.integration.use_cases import controlled_files

    _, pm, project, _ = _approved_trial()
    row = FileObject.objects.get(pk=upload(pm, project.pk).json()["file_id"])
    storage = get_file_storage(row)
    original_open = storage.open

    def changing_open(*args, **kwargs):
        stream = original_open(*args, **kwargs)
        FileObject.objects.filter(pk=row.pk).update(checksum="changed")
        return stream

    monkeypatch.setattr(storage, "open", changing_open)
    monkeypatch.setattr(controlled_files, "get_file_storage", lambda row: storage)
    assert pm.get(f"/api/v1/integrations/files/{row.pk}/{suffix}").status_code == 409


def test_preview_uses_frozen_tos_location_and_records_audit(monkeypatch):
    from django.core.files.base import ContentFile

    from modules.audit.models import BusinessOperation
    from modules.integration.storage import TOSStorage
    from modules.integration.tests.test_storage import FakeTOSClient

    _, pm, project, _ = _approved_trial()
    row = FileObject.objects.get(pk=upload(pm, project.pk).json()["file_id"])
    client = FakeTOSClient()
    monkeypatch.setattr(TOSStorage, "client", client)
    row.storage_backend = "TOS"
    row.storage_location = dict(
        endpoint="old-endpoint",
        region="old-region",
        bucket_name="old-bucket",
        key_prefix="old-prefix",
        config_version="v1",
    )
    row.save()
    get_file_storage(row).save(row.storage_key, ContentFile(PNG))
    response = pm.get(f"/api/v1/integrations/files/{row.pk}/preview")
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == PNG
    assert BusinessOperation.objects.filter(action="file.previewed", object_id=str(row.pk)).exists()
    response.close()
