"""Incentive staging keeps durable ownership and frozen locators."""

import pytest
from django.core.files.storage import default_storage
from tests import test_project_incentive_runtime as baseline

from modules.integration.models import ProjectIncentiveAttachment
from modules.integration.storage import save_owned_upload
from modules.integration.use_cases import project_incentive_jobs as runtime

ctx, source, job = baseline.ctx, baseline.source, baseline.job
fake_reader = baseline.fake_reader

pytestmark = pytest.mark.django_db(transaction=True)


def test_binary_has_private_durable_reservation_before_upload(source, job, monkeypatch, settings):
    settings.LEGACY_MEDIA_ROOT = default_storage.location
    observed = []

    def upload(storage, key, content):
        reservation = ProjectIncentiveAttachment.objects.get(storage_key=key)
        assert reservation.current is False
        assert reservation.status != "READY"
        assert reservation.storage_backend == "LOCAL"
        observed.append(reservation.pk)
        return save_owned_upload(storage, key, content)

    monkeypatch.setattr(runtime, "save_owned_upload", upload, raising=False)
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    assert len(observed) == 2
    assert set(observed) == set(
        ProjectIncentiveAttachment.objects.filter(current=True).values_list("pk", flat=True)
    )


def test_interrupted_upload_retains_private_key_for_retry(source, job, monkeypatch, settings):
    settings.LEGACY_MEDIA_ROOT = default_storage.location

    def upload(storage, key, content):
        save_owned_upload(storage, key, content)
        raise RuntimeError("synthetic interruption")

    monkeypatch.setattr(runtime, "save_owned_upload", upload, raising=False)
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    rows = list(ProjectIncentiveAttachment.objects.exclude(storage_key=""))
    assert len(rows) == 2
    assert all(row.status != "READY" for row in rows)
    keys = {row.storage_key for row in rows}
    assert all(default_storage.exists(key) for key in keys)
    monkeypatch.setattr(runtime, "save_owned_upload", save_owned_upload)
    job.refresh_from_db()
    job.state, job.attempt_count, job.next_attempt_at = "PENDING", 0, None
    job.save()
    runtime.process_job(job.pk)
    assert set(ProjectIncentiveAttachment.objects.values_list("storage_key", flat=True)) == keys
    assert ProjectIncentiveAttachment.objects.filter(current=True, status="READY").count() == 2


def test_cached_publication_preserves_locator_changed_by_migration(source, job, monkeypatch):
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    target = {
        "endpoint": "synthetic",
        "region": "test-region",
        "bucket_name": "test-bucket",
        "key_prefix": "test-prefix",
        "config_version": "v1",
    }

    def migrate_during_revalidation(count):
        if count == 2:
            ProjectIncentiveAttachment.objects.update(
                storage_backend="TOS", storage_location=target
            )

    fake_reader(monkeypatch, on_fetch=migrate_during_revalidation)
    job.refresh_from_db()
    job.state, job.attempt_count, job.next_attempt_at = "PENDING", 0, None
    job.save()
    runtime.process_job(job.pk)
    rows = list(ProjectIncentiveAttachment.objects.filter(current=True))
    assert len(rows) == 2
    assert all(row.storage_backend == "TOS" and row.storage_location == target for row in rows)


def test_explicit_local_incentive_download_ignores_new_default(
    ctx, source, job, monkeypatch, settings
):
    from granular_helpers import grant_operation
    from modules.annotation.models import ProjectIncentivePlan
    from modules.integration import services

    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    for code in ("annotation.view_project", "annotation.view_project_incentive_plans"):
        grant_operation(ctx.person, code)
    row = ProjectIncentiveAttachment.objects.get(current=True, group="rules")
    settings.STORAGES = {"default": {"BACKEND": "modules.integration.storage.TOSStorage"}}
    response = services.project_incentive_attachment_download(
        ctx.actor, ProjectIncentivePlan.objects.get().pk, row.pk
    )
    assert b"".join(response.streaming_content) == b"synthetic file"
    response.close()
