from io import BytesIO

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.base import File
from django.test import Client
from PIL import Image
from tests import test_project_incentive_runtime as baseline
from tests.test_file_previews import pdf

from granular_helpers import grant_operation
from modules.annotation.models import ProjectIncentivePlan
from modules.iam.models import FeishuIdentity
from modules.integration import services
from modules.integration.models import ProjectIncentiveAttachment
from modules.integration.use_cases import project_incentive_files, project_incentive_jobs

ctx, source, job = baseline.ctx, baseline.source, baseline.job
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def archived(ctx, source, job, monkeypatch):
    buffer = BytesIO()
    Image.new("RGB", (2, 2), "white").save(buffer, format="PNG")
    data = buffer.getvalue()
    baseline.fake_reader(monkeypatch, download=lambda url: data)
    project_incentive_jobs.process_job(job.pk)
    for code in ("annotation.view_project", "annotation.view_project_incentive_plans"):
        grant_operation(ctx.person, code)
    return ProjectIncentivePlan.objects.get(), data


@pytest.mark.parametrize("group", ["rules", "financial"])
def test_incentive_preview_uses_real_mime_and_current_sensitive_permission(ctx, archived, group):
    plan, data = archived
    row = ProjectIncentiveAttachment.objects.get(current=True, group=group)
    client = Client()
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    base = f"/api/v1/integrations/project-incentives/plans/{plan.pk}/attachments/{row.pk}"
    for suffix in ("info", "preview"):
        assert Client().get(base + "/" + suffix).status_code == 401
    if group == "financial":
        assert client.get(base + "/info").status_code == 403
        assert client.get(base + "/preview").status_code == 403
        grant_operation(ctx.person, "annotation.view_project_incentive_sensitive_attachments")
    info = client.get(base + "/info")
    assert info.status_code == 200, info.content
    assert info.json() == dict(
        name=row.name, content_type="image/png", size=len(data), preview_kind="image"
    )
    assert info["Cache-Control"] == "private, no-store"
    response = client.get(base + "/preview")
    assert response.status_code == 200
    assert response["Content-Type"] == "image/png"
    assert response["Content-Disposition"].startswith("inline;")
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Cache-Control"] == "private, no-store"
    assert b"".join(response.streaming_content) == data
    response.close()
    ProjectIncentiveAttachment.objects.filter(pk=row.pk).update(current=False)
    assert client.get(base + "/info").status_code == 404
    assert client.get(base + "/preview").status_code == 404


@pytest.mark.parametrize("mode", ["info", "preview"])
def test_incentive_preview_rechecks_identity_after_read_and_closes_stream(
    ctx, archived, monkeypatch, mode
):
    plan, _ = archived
    row = ProjectIncentiveAttachment.objects.get(current=True, group="rules")
    storage = project_incentive_files.get_file_storage(row)
    original_open = storage.open
    opened = []

    class RevokingFile(File):
        def read(self, *args, **kwargs):
            data = self.file.read(*args, **kwargs)
            grant_operation(ctx.person, "annotation.view_project_incentive_plans", effect="deny")
            return data

    def slow_open(*args, **kwargs):
        stream = original_open(*args, **kwargs)
        opened.append(stream)
        return RevokingFile(stream)

    monkeypatch.setattr(storage, "open", slow_open)
    monkeypatch.setattr(project_incentive_files, "get_file_storage", lambda row: storage)
    with pytest.raises(PermissionDenied):
        if mode == "info":
            services.project_incentive_attachment_info(ctx.actor, plan.pk, row.pk)
        else:
            services.project_incentive_attachment_download(ctx.actor, plan.pk, row.pk, preview=True)
    assert opened[0].closed


@pytest.mark.parametrize("data", [b"<svg/>", b"not image", pdf(True)])
def test_incentive_unvalidated_source_content_cannot_be_previewed(ctx, archived, data):
    plan, _ = archived
    row = ProjectIncentiveAttachment.objects.get(current=True, group="rules")
    with project_incentive_files.get_file_storage(row).open(row.storage_key, "wb") as stream:
        stream.write(data)
    ProjectIncentiveAttachment.objects.filter(pk=row.pk).update(size=len(data))
    info = services.project_incentive_attachment_info(ctx.actor, plan.pk, row.pk)
    assert info["preview_kind"] == "unsupported"
    from ninja.errors import HttpError

    with pytest.raises(HttpError) as rejected:
        services.project_incentive_attachment_download(ctx.actor, plan.pk, row.pk, preview=True)
    assert rejected.value.status_code == 422
