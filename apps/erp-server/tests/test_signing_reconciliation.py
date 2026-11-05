from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from tests.test_quotations import setup_quote
from tests.test_rev7_startup import submit, waiting_project

from modules.annotation.models import ProjectSigning, ProjectSigningRevision
from modules.annotation.services import reconcile_project_signing
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_preview_preserves_missing_historical_evidence_and_apply_flags_it():
    pmo, _, project, _, _ = setup_quote()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    file = FileObject.objects.create(
        project=project,
        uploader=actor,
        purpose="SIGNING",
        status="READY",
        storage_key="synthetic/missing-proof.pdf",
        original_name="proof.pdf",
        content_type="application/pdf",
        size=1,
        checksum="0" * 64,
    )
    signing = ProjectSigning.objects.get(project=project)
    signing.required = True
    signing.state = "CONFIRMED"
    signing.signing_confirmed_at = timezone.now()
    signing.signing_file = file
    signing.save()
    initial = signing.version
    with patch(
        "modules.integration.services.file_object_exists",
        return_value=False,
    ):
        preview = reconcile_project_signing(project_id=project.pk)
        assert preview["invalid_files"] == 1
        signing.refresh_from_db()
        assert signing.state == "CONFIRMED" and signing.version == initial
        applied = reconcile_project_signing(actor=actor, apply=True, project_id=project.pk)
    assert applied["invalid_files"] == 1
    signing.refresh_from_db()
    assert signing.state == "HISTORICAL" and signing.version == initial + 1
    assert ProjectSigningRevision.objects.get(signing=signing).action == "INVALIDATED"


def test_storage_outage_never_invalidates_existing_evidence():
    pmo, _, project, _, _ = setup_quote()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    file = FileObject.objects.create(
        project=project,
        uploader=actor,
        purpose="SIGNING",
        status="READY",
        storage_key="synthetic/proof.pdf",
        original_name="proof.pdf",
        content_type="application/pdf",
        size=1,
        checksum="0" * 64,
    )
    ProjectSigning.objects.filter(project=project).update(
        required=True, state="CONFIRMED", signing_file=file, signing_confirmed_at=timezone.now()
    )
    with patch(
        "modules.integration.services.file_object_exists",
        side_effect=OSError,
    ):
        report = reconcile_project_signing(actor=actor, apply=True, project_id=project.pk)
    assert report["storage_unavailable"] == 1
    assert report["invalid_files"] == 0
    assert ProjectSigning.objects.get(project=project).state == "CONFIRMED"


def test_storage_probe_releases_business_transaction_and_revalidates_signing():
    from django.db import connection

    pmo, _, project, _, _ = setup_quote()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    file = FileObject.objects.create(
        project=project,
        uploader=actor,
        purpose="SIGNING",
        status="READY",
        storage_key="synthetic/concurrent.pdf",
        original_name="proof.pdf",
        content_type="application/pdf",
        size=1,
        checksum="0" * 64,
    )
    ProjectSigning.objects.filter(project=project).update(
        required=True,
        state="CONFIRMED",
        signing_file=file,
        signing_confirmed_at=timezone.now(),
    )
    depth = len(connection.atomic_blocks)
    observed_depths = []

    def probe(file_id):
        observed_depths.append(len(connection.atomic_blocks))
        signing = ProjectSigning.objects.get(project=project)
        signing.version += 1
        signing.save(update_fields=["version"])
        return False

    with patch("modules.integration.services.file_object_exists", side_effect=probe):
        report = reconcile_project_signing(actor=actor, apply=True, project_id=project.pk)
    assert observed_depths == [depth]
    assert report["storage_unavailable"] == 1
    assert report["invalid_files"] == 0
    assert ProjectSigning.objects.get(project=project).state == "CONFIRMED"


def test_reconcile_starts_only_ready_waiting_projects():
    from modules.annotation.models import Project

    user, actor, project = waiting_project(signing=True)
    submit(user, project, "MANAGEMENT")
    with patch(
        "modules.annotation.use_cases.project_startup.evaluate_project_startup", return_value=False
    ):
        submit(user, project, "OUTPUT")
    preview = reconcile_project_signing(project_id=project.pk)
    assert preview["ready_to_start"] == 1
    project.refresh_from_db()
    assert project.status == "WAITING_START"
    assert reconcile_project_signing(actor=actor, apply=True, project_id=project.pk)["started"] == 1
    Project.objects.filter(pk=project.pk).update(status="CLOSED")
    assert reconcile_project_signing(actor=actor, apply=True, project_id=project.pk)["started"] == 0
    project.refresh_from_db()
    assert project.status == "CLOSED"


@pytest.mark.parametrize("revoked", ["is_superuser", "is_active"])
def test_reconciliation_rechecks_current_administrator_instead_of_stale_actor(revoked):
    pmo, _, project, _, _ = setup_quote()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    get_user_model().objects.filter(pk=actor.pk).update(**{revoked: False})
    assert actor.is_superuser and actor.is_active
    before = ProjectSigning.objects.get(project=project).version
    with pytest.raises(PermissionDenied):
        reconcile_project_signing(actor=actor, apply=True, project_id=project.pk)
    assert ProjectSigning.objects.get(project=project).version == before
