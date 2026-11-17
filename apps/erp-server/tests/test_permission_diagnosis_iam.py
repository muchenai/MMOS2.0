"""Object diagnosis authorization and safe explicit contract."""

import importlib
from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from pydantic import ValidationError

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.models import Customer, Project
from modules.audit.models import BusinessOperation
from modules.hr.models import Person, PersonnelChange
from modules.iam import services
from modules.iam.models import (
    AuthorizationRevision,
    FeishuIdentity,
    IntegrationAuthorityGrant,
    User,
)
from test_approval_inbox import approval_config, ingest  # noqa: F401
from test_approval_inbox import request as signed_request
from test_approval_lifecycle_pipeline import pipeline as lifecycle_pipeline  # noqa: F401
from test_approval_lifecycle_pipeline import process
from test_resignation_authorization_boundaries import pipeline  # noqa: F401

URL = "/api/v1/iam/authorization/diagnosis"


@pytest.fixture
def diagnosis(settings):
    evaluator, _ = create_ready_actor(settings, suffix="diagnosis-admin")
    User.objects.filter(pk=evaluator.pk).update(is_superuser=True)
    subject, person = create_ready_actor(settings, suffix="diagnosis-subject")
    project = Project.objects.create(
        project_code="DIAG",
        project_name="诊断项目",
        pm=person,
        customer=Customer.objects.create(customer_code="DIAG", customer_name="诊断客户"),
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    return evaluator, subject, person, project


def diagnose(evaluator, person, project):
    return services.permission_diagnosis(
        evaluator,
        {
            "person_id": person.pk,
            "object_type": "project",
            "object_id": project.pk,
            "operation": "project_cost.view",
        },
    )


def login(client, actor):
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()


def test_diagnosis_contract_rejects_unknown_or_mismatched_operation():
    schema = importlib.import_module("modules.iam.diagnosis_schemas")
    for operation, object_type in (
        ("unknown", "project"),
        ("application.approve", "project"),
        ("quotation.submit", "application"),
    ):
        with pytest.raises(ValidationError):
            schema.PermissionDiagnosisInput(
                person_id=1, object_type=object_type, object_id=2, operation=operation
            )


@pytest.mark.django_db
def test_diagnosis_guard_is_fresh_and_superuser_only():
    guard = getattr(services, "require_permission_diagnosis", None)
    assert callable(guard)
    admin = User.objects.create(username="diagnosis-admin", is_superuser=True)
    ordinary = User.objects.create(username="diagnosis-ordinary")
    assert guard(admin).pk == admin.pk
    with pytest.raises(PermissionDenied):
        guard(ordinary)
    User.objects.filter(pk=admin.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        guard(admin)


@pytest.mark.django_db
def test_ordinary_explicit_permission_never_enables_diagnosis(diagnosis):
    _, subject, person, project = diagnosis
    subject.user_permissions.add(Permission.objects.get(codename="diagnose_object_permissions"))
    assert not services.can_diagnose_object_permissions(subject)
    with pytest.raises(PermissionDenied):
        diagnose(subject, person, project)


@pytest.mark.django_db
def test_diagnosis_guard_rejects_integration_authority_even_when_flag_is_false(diagnosis):
    evaluator, _, person, _ = diagnosis
    IntegrationAuthorityGrant.objects.create(
        principal=evaluator,
        app_id="app",
        tenant_key="test-tenant",
        company=person.organization,
        operation="RESIGNATION",
        is_active=False,
        valid_until=timezone.now() - timedelta(days=1),
    )
    with pytest.raises(PermissionDenied):
        services.require_permission_diagnosis(evaluator)


@pytest.mark.django_db
def test_diagnosis_guard_rejects_access_cutoff_before_worker_runs(request, monkeypatch):
    state = request.getfixturevalue("pipeline")
    evaluator = state["user"]
    User.objects.filter(pk=evaluator.pk).update(is_superuser=True)
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at - timedelta(seconds=1))
    assert services.require_permission_diagnosis(evaluator).pk == evaluator.pk
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    with pytest.raises(PermissionDenied):
        services.require_permission_diagnosis(evaluator)
    assert User.objects.get(pk=evaluator.pk).is_active


@pytest.mark.django_db
def test_diagnosis_options_recheck_evaluator(diagnosis, monkeypatch):
    from modules.annotation import services as annotation_services

    evaluator, _, _, _ = diagnosis
    original = annotation_services.permission_diagnosis_options

    def revoke(*args, **kwargs):
        result = original(*args, **kwargs)
        User.objects.filter(pk=evaluator.pk).update(is_superuser=False)
        return result

    monkeypatch.setattr(annotation_services, "permission_diagnosis_options", revoke)
    with pytest.raises(PermissionDenied):
        services.permission_diagnosis_options(evaluator, object_type="project")


@pytest.mark.django_db
def test_diagnosis_unlinked_subject_is_safe_blocked(diagnosis):
    evaluator, _, _, project = diagnosis
    person = Person.objects.create(employee_no="NO-USER", name="未关联人员")
    data = diagnose(evaluator, person, project)
    assert data["outcome"] == "blocked"
    assert data["subject_user_id"] is None
    assert any(row["reason_code"] == "identity.user_missing" for row in data["checks"])


@pytest.mark.django_db
@pytest.mark.parametrize(
    "state", ["effective", "expired", "not_started", "inactive", "legacy_ignored"]
)
def test_diagnosis_reports_source_state_without_using_invalid_grants(diagnosis, state):
    evaluator, _, person, project = diagnosis
    activate_granular_permissions()
    now = timezone.now()
    kwargs = {
        "expired": {"valid_until": now - timedelta(seconds=1)},
        "not_started": {"valid_from": now + timedelta(days=1)},
        "inactive": {"is_active": False},
        "legacy_ignored": {"is_legacy_source": True},
    }.get(state, {})
    for code in ("annotation.view_project", "annotation.view_operating_reports"):
        grant_operation(person, code)
    scope = grant_operation(person, "annotation.view_operating_cost", **kwargs)
    data = diagnose(evaluator, person, project)
    permission = next(
        p for p in data["permissions"] if p["code"] == "annotation.view_operating_cost"
    )
    source = next(s for s in permission["sources"] if s["reference"] == f"scope:{scope.pk}")
    assert source["state"] == state
    assert source["matches_object"] is True
    assert permission["allowed"] is (state == "effective")


@pytest.mark.django_db
def test_diagnosis_explicit_deny_and_legacy_cache_are_fresh(diagnosis):
    evaluator, subject, person, project = diagnosis
    subject.user_permissions.add(Permission.objects.get(codename="view_project"))
    subject.get_all_permissions()
    assert diagnose(evaluator, person, project)["outcome"] == "allowed"
    grant_operation(person, "annotation.view_project", "self", effect="deny")
    data = diagnose(evaluator, person, project)
    assert data["outcome"] == "blocked"
    permission = next(p for p in data["permissions"] if p["code"] == "annotation.view_project")
    assert not permission["allowed"]
    assert any(s["effect"] == "deny" and s["state"] == "effective" for s in permission["sources"])


@pytest.mark.django_db
def test_legacy_manager_scope_explains_derived_project_permission(diagnosis):
    evaluator, _, person, project = diagnosis
    grant = grant_operation(person, "annotation.manage_all_projects")
    data = diagnose(evaluator, person, project)
    permission = next(p for p in data["permissions"] if p["code"] == "annotation.view_project")
    assert permission["allowed"]
    assert permission["effective_scope"] == "all"
    assert any(
        source["reference"] == f"scope:{grant.pk}" and source["state"] == "effective"
        for source in permission["sources"]
    )


@pytest.mark.django_db
def test_legacy_pmo_global_source_uses_the_same_explicit_iam_summary(diagnosis):
    from modules.iam.use_cases.authorization import evaluation_context, explanation
    from modules.iam.use_cases.diagnosis_sources import permission_sources

    _, subject, person, project = diagnosis
    code = "annotation.assign_application_pm"
    grant_operation(person, code)
    now = timezone.now()
    context = evaluation_context(now, person_id=person.pk)
    result = permission_sources(
        subject,
        person,
        [code],
        context=context,
        info=explanation(person, now, context),
        now=now,
        granular=False,
        owner=project.pm_id,
        assigned=False,
    )
    assert (
        services.project_authorization_summary(subject, permission_codes=(code,))["scopes"][code]
        == "all"
    )
    assert result[0]["allowed"]
    assert result[0]["effective_scope"] == "all"


@pytest.mark.django_db
def test_diagnosis_only_appends_whitelisted_audit_and_does_not_create_revision(diagnosis):
    evaluator, subject, person, project = diagnosis
    subject.user_permissions.add(Permission.objects.get(codename="view_project"))
    AuthorizationRevision.objects.all().delete()
    with CaptureQueriesContext(connection) as queries:
        data = diagnose(evaluator, person, project)
    writes = [
        q["sql"]
        for q in queries
        if q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
    ]
    assert len(writes) == 1
    assert "audit_businessoperation" in writes[0]
    assert data["authorization_revision"] is None
    event = BusinessOperation.objects.get(action="authorization.diagnosed")
    assert set(event.after) == {
        "evaluator_id",
        "person_id",
        "subject_user_id",
        "object_type",
        "object_id",
        "operation",
        "outcome",
        "reason_codes",
    }
    assert event.before == {}
    assert event.reason == ""


@pytest.mark.django_db
def test_diagnosis_rechecks_evaluator_after_domain_facts(diagnosis, monkeypatch):
    from modules.annotation import services as annotation_services

    evaluator, _, person, project = diagnosis
    original = annotation_services.permission_diagnosis_facts

    def revoke(*args, **kwargs):
        facts = original(*args, **kwargs)
        User.objects.filter(pk=evaluator.pk).update(is_superuser=False)
        return facts

    monkeypatch.setattr(annotation_services, "permission_diagnosis_facts", revoke)
    with pytest.raises(PermissionDenied):
        diagnose(evaluator, person, project)
    assert not BusinessOperation.objects.filter(action="authorization.diagnosed").exists()


@pytest.mark.django_db
def test_diagnosis_api_contract_and_options(diagnosis, client):
    evaluator, _, person, project = diagnosis
    login(client, evaluator)
    assert client.get(URL + "/options", {"object_type": "project", "limit": 51}).status_code == 422
    assert (
        client.post(
            URL,
            data={
                "person_id": person.pk,
                "object_type": "project",
                "object_id": project.pk,
                "operation": "application.approve",
            },
            content_type="application/json",
        ).status_code
        == 422
    )
    response = client.get(URL + "/options", {"object_type": "project", "search": "DIAG"})
    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert set(response.json()["items"][0]) == {"id", "label"}
    response = client.post(
        URL,
        data={
            "person_id": person.pk,
            "object_type": "project",
            "object_id": project.pk,
            "operation": "project_cost.view",
        },
        content_type="application/json",
    )
    assert response.status_code == 200
    data = response.json()
    assert data["evaluator_id"] == evaluator.pk
    assert data["subject_user_id"] != evaluator.pk
    assert data["outcome"] == "blocked"
