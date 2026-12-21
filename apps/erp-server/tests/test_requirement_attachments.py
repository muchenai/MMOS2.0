from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from ninja.errors import HttpError
from PIL import Image
from tests.test_requirement_unpublish import BASE, authenticated_client, post
from tests.test_requirement_unpublish import context as context

from granular_helpers import create_ready_actor, grant_operation
from modules.annotation.models import ProjectRequirement
from modules.iam.models import BusinessPermissionCutover
from modules.integration import services
from modules.integration.models import FileObject
from modules.integration.use_cases.file_validation import validate_upload

pytestmark = pytest.mark.django_db


def image(name="screen.png"):
    stream = BytesIO()
    Image.new("RGB", (16, 16), "blue").save(stream, "PNG")
    return SimpleUploadedFile(name, stream.getvalue(), "image/png")


def payload(customer, **values):
    return {"name": "图文需求", "customer_id": customer.pk, "business_type": "语音", **values}


def test_browser_upload_atomic_bind_and_read(context):
    _, client, customer = context
    url = "/api/v1/annotation-projects/requirement-attachments"
    response = client.post(url, {"file": image()})
    assert response.status_code == 200, response.content
    pk = response.json()["file_id"]
    body = payload(customer, attachment_file_ids=[pk, pk + 10])
    assert post(client, BASE, body).status_code == 422
    assert not ProjectRequirement.objects.filter(name=body["name"]).exists()
    assert FileObject.objects.get(pk=pk).owner_kind == "REQUIREMENT_STAGING"
    body.update(attachment_file_ids=[pk], idempotency_key=str(uuid4()))
    result = post(client, BASE, body)
    assert result.status_code == 200, result.content
    row = result.json()
    assert row["attachment_count"] == 1
    assert row["attachments"][0]["source_channel"] == "WEB"
    assert post(client, BASE, body).json()["id"] == row["id"]
    assert (
        post(client, BASE, payload(customer, name="其他", attachment_file_ids=[pk])).status_code
        == 422
    )
    stream = client.get(f"{BASE}/{row['id']}/attachments/{pk}?preview=true")
    assert stream.status_code == 200
    assert "no-store" in stream["Cache-Control"]
    assert b"".join(stream.streaming_content).startswith(b"\x89PNG")
    assert client.post(url, {"file": SimpleUploadedFile("bad.png", b"wrong")}).status_code == 422
    assert client.post(url, {"file": SimpleUploadedFile("bad.csv", b"=A1,2")}).status_code == 422
    late = client.post(url, {"file": image()}).json()["file_id"]
    FileObject.objects.filter(pk__in=[pk, late]).update(
        created_at=timezone.now() - timedelta(days=2)
    )
    services.cleanup_unpublished_files()
    assert FileObject.objects.get(pk=pk).owner_kind == "REQUIREMENT"
    assert FileObject.objects.get(pk=late).status == "EXPIRED"


def test_ocr_requires_all_originals_and_matching_receipt(context):
    actor, client, customer = context
    ids = [
        services.cli_upload_file(
            actor,
            project_id=None,
            purpose="REQUIREMENT_ATTACHMENT",
            upload=image(str(i) + ".png"),
            idempotency_key=str(uuid4()),
            operation_revision="1",
        )["file_id"]
        for i in range(2)
    ]
    with patch(
        "modules.integration.work_experience_provider.PaddleOCRClient.recognize",
        return_value="业务类型：语音",
    ):
        result = services.recognize_requirement_images(actor, ids)
    assert result["images"][0]["suggestions"] == {"business_type": "语音"}
    body = payload(
        customer,
        attachment_file_ids=ids[:1],
        ocr_source_file_ids=ids,
        ocr_receipt=result["ocr_receipt"],
    )
    assert post(client, BASE, body).status_code == 422
    body.update(attachment_file_ids=ids)
    for invalid in ({"ocr_receipt": "invalid"}, {"ocr_source_file_ids": ids[::-1]}):
        assert post(client, BASE, {**body, **invalid}).status_code == 422
    assert not ProjectRequirement.objects.filter(name=body["name"]).exists()
    response = post(client, BASE, body)
    assert response.status_code == 200, response.content
    assert [item["file_id"] for item in response.json()["attachments"]] == ids
    assert all(item["is_ocr_source"] for item in response.json()["attachments"])


def test_lease_owner_and_summary_only_access(context, settings):
    _, client, customer = context
    other, person = create_ready_actor(settings, suffix="material-summary")
    if BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR":
        grant_operation(person, "annotation.view_available_requirements", "all")
    else:
        other.user_permissions.add(
            Permission.objects.get(content_type__app_label="annotation", codename="view_project")
        )
    viewer = authenticated_client(other)
    url = "/api/v1/annotation-projects/requirement-attachments"
    pk = client.post(url, {"file": image()}).json()["file_id"]
    body = payload(customer, attachment_file_ids=[pk])
    saved = timezone.now()
    FileObject.objects.filter(pk=pk).update(uploader=other)
    assert post(client, BASE, body).status_code == 422
    FileObject.objects.filter(pk=pk).update(
        uploader=context[0], created_at=saved - timedelta(hours=24)
    )
    assert post(client, BASE, body).status_code == 422
    assert not ProjectRequirement.objects.filter(name=body["name"]).exists()
    FileObject.objects.filter(pk=pk).update(created_at=saved)
    requirement = post(client, BASE, body).json()
    detail = f"{BASE}/{requirement['id']}/attachments"
    assert viewer.get(BASE + "/available").status_code == 200
    for address in (detail, f"{detail}/{pk}", f"{detail}/{pk}?preview=true"):
        assert viewer.get(address).status_code == 403
    assert viewer.post(url, {"file": image()}).status_code == 403


def test_requirement_count_and_total_size_limits(context):
    _, client, customer = context
    url = "/api/v1/annotation-projects/requirement-attachments"
    ids = [client.post(url, {"file": image()}).json()["file_id"] for _ in range(11)]
    assert post(client, BASE, payload(customer, attachment_file_ids=ids)).status_code == 422
    limit = 5 * 1024 * 1024
    files = FileObject.objects.filter(pk__in=ids[:10])
    files.update(size=limit)
    FileObject.objects.filter(pk=ids[0]).update(size=limit + 1)
    body = payload(customer, attachment_file_ids=ids[:10])
    assert post(client, BASE, body).status_code == 422
    assert files.filter(owner_kind="REQUIREMENT_STAGING").count() == 10
    FileObject.objects.filter(pk=ids[0]).update(size=limit)
    response = post(client, BASE, body)
    assert response.status_code == 200, response.content
    assert response.json()["attachment_count"] == 10


@pytest.mark.parametrize(("name", "limit_mb"), [("sample.png", 10), ("sample.txt", 20)])
def test_individual_upload_limits(name, limit_mb):
    prefix = image().read() if name.endswith(".png") else b"text"
    data = prefix.ljust(limit_mb * 1024 * 1024, b" ")
    assert validate_upload(SimpleUploadedFile(name, data), requirement=True)[0] == data
    with pytest.raises(HttpError, match="大小限制"):
        validate_upload(SimpleUploadedFile(name, data + b" "), requirement=True)


def test_requirement_image_dimensions():
    for width in [8000, 8001]:
        stream = BytesIO()
        Image.new("1", (width, 4000)).save(stream, "PNG")
        upload = SimpleUploadedFile("dimensions.png", stream.getvalue())
        if width == 8000:
            assert validate_upload(upload, requirement=True)[1] == "image/png"
        else:
            with pytest.raises(HttpError, match="内容损坏"):
                validate_upload(upload, requirement=True)
