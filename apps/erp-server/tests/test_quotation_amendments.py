from decimal import Decimal

import pytest
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from tests.test_quotations import create, post, review, setup_quote

from modules.annotation.models import AcceptanceBatch, ProjectQuote
from modules.approval.models import ApprovalTask

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects"


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def grant(client, *codes):
    for code in codes:
        Permission.objects.get_or_create(
            content_type=ContentType.objects.get_for_model(ProjectQuote),
            codename=code,
            defaults={"name": code},
        )[0].user_set.add(client.session["_auth_user_id"])


def approved():
    pmo, pm, project, _, payload = setup_quote()
    quote = create(pm, payload)
    response = review(pmo, quote)
    assert response.status_code == 200, response.content
    return pmo, pm, project, response.json()


def plan(quote, **extra):
    return dict(
        version=quote["version"],
        pricing_method="计件",
        unit_price="2.500000",
        project_plan="新计划",
        theoretical_output="新产值",
        reason="客户确认新价格",
        history=[],
        **extra,
    )


def preview(client, project, payload):
    response = post(client, f"{BASE}/projects/{project.pk}/quotation-amendments/preview", payload)
    assert response.status_code == 200, response.content
    return response.json()


def submit(client, project, payload, *, direct=False, key="amend-1"):
    impact = preview(client, project, payload)
    return post(
        client,
        f"{BASE}/projects/{project.pk}/quotation-amendments",
        {
            **payload,
            "preview_fingerprint": impact["fingerprint"],
            "idempotency_key": key,
            "direct": direct,
        },
    )


def test_request_keeps_quote_and_original_snapshot_until_other_reviewer_approves():
    pmo, pm, project, quote = approved()
    grant(pm, "request_quotation_amendment", "review_quotation_amendment")
    grant(pmo, "review_quotation_amendment")
    original = ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION").details
    response = submit(pm, project, plan(quote))
    assert response.status_code == 200, response.content
    row = response.json()
    assert row["status"] == "SUBMITTED"
    assert ProjectQuote.objects.get(pk=quote["quote_id"]).unit_price == Decimal("1.123456")
    path = f"{BASE}/quotation-amendments/{row['id']}/review"
    action = dict(version=row["version"], decision="APPROVE", reason="同意")
    assert post(pm, path, action).status_code == 403
    response = post(pmo, path, action)
    assert response.status_code == 200, response.content
    effective = ProjectQuote.objects.get(pk=quote["quote_id"])
    assert effective.unit_price == Decimal("2.5")
    assert effective.version == quote["version"] + 1
    assert ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION").details == original
    project.refresh_from_db()
    assert project.status == "OPERATING"


def test_direct_requires_exact_permission_and_replays_without_duplicate_events():
    pmo, _, project, quote = approved()
    from modules.iam.models import User

    user = User.objects.get(pk=pmo.session["_auth_user_id"])
    user.is_superuser = False
    user.save(update_fields=["is_superuser"])
    user.user_permissions.add(
        *Permission.objects.filter(
            codename__in=[
                "view_project",
                "manage_all_projects",
                "view_quotation",
                "change_quotation",
                "review_quotation",
            ]
        )
    )
    response = post(pmo, f"{BASE}/projects/{project.pk}/quotation-amendments/preview", plan(quote))
    assert response.status_code == 403
    grant(pmo, "apply_quotation_amendment")
    payload = plan(quote)
    impact = preview(pmo, project, payload)
    data = {
        **payload,
        "direct": True,
        "idempotency_key": "direct",
        "preview_fingerprint": impact["fingerprint"],
    }
    path = f"{BASE}/projects/{project.pk}/quotation-amendments"
    first = post(pmo, path, data)
    assert first.status_code == 200, first.content
    assert post(pmo, path, data).json() == first.json()
    assert not ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_QUOTATION_AMENDMENT"
    ).exists()
    assert ProjectQuote.objects.get(pk=quote["quote_id"]).events.filter(action="AMEND").count() == 1


@pytest.mark.parametrize("workflow_version", [1, 2])
def test_history_updates_draft_atomically_and_rejects_stale_preview(workflow_version):
    pmo, _, project, quote = approved()
    grant(pmo, "apply_quotation_amendment", "adjust_quotation_history")
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="草稿",
        delivery_scope="一批",
        amount="100",
        tax_basis="INCLUSIVE",
        tax_amount=Decimal("5.00"),
        workflow_version=workflow_version,
        recorded_by_id=pmo.session["_auth_user_id"],
    )
    payload = plan(quote)
    payload["history"] = [{"batch_id": batch.pk, "target_amount": "0.00"}]
    impact = preview(pmo, project, payload)
    batch.version += 1
    batch.save()
    response = post(
        pmo,
        f"{BASE}/projects/{project.pk}/quotation-amendments",
        {
            **payload,
            "direct": True,
            "idempotency_key": "stale",
            "preview_fingerprint": impact["fingerprint"],
        },
    )
    assert response.status_code == 409
    batch.refresh_from_db()
    assert batch.amount == Decimal("100")
    response = submit(pmo, project, payload, direct=True)
    assert response.status_code == 200, response.content
    batch.refresh_from_db()
    assert batch.amount == 0
    event = batch.events.get(action="QUOTATION_AMEND")
    assert event.before["amount"] == "100.00"
    assert event.before["tax_amount"] == "5.00"
    assert batch.tax_basis is batch.tax_amount is batch.tax_confirmed_at is None


def test_todo_dispatch_withdraw_return_and_pending_direct_conflict():
    pmo, pm, project, quote = approved()
    grant(pm, "request_quotation_amendment")
    row = submit(pm, project, plan(quote)).json()
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION_AMENDMENT")
    todos = pmo.get("/api/v1/approvals/todos").json()
    assert any(item["amendment_id"] == row["id"] and item["can_review"] for item in todos["items"])
    detail = pmo.get(f"/api/v1/approvals/todos/{task.pk}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["amendment"]["before"]["unit_price"] == "1.123456"
    assert submit(pmo, project, plan(quote), direct=True).status_code == 409
    response = post(
        pm,
        f"{BASE}/quotation-amendments/{row['id']}/withdraw",
        dict(version=row["version"], reason="重新确认"),
    )
    assert response.status_code == 200, response.content
    assert ProjectQuote.objects.get(pk=quote["quote_id"]).unit_price == Decimal("1.123456")
    next_row = submit(pm, project, plan(quote), key="retry").json()
    next_task = ApprovalTask.objects.get(
        instance__approval_type="PROJECT_QUOTATION_AMENDMENT", instance__object_id=next_row["id"]
    )
    returned = post(
        pmo,
        f"/api/v1/approvals/todos/{next_task.pk}/review",
        dict(version=next_row["version"], decision="RETURN", reason="需补确认"),
    )
    assert returned.status_code == 200, returned.content
    assert returned.json()["status"] == "RETURNED"


@pytest.mark.parametrize("status", ["SUBMITTED", "INTERNAL_APPROVED", "PROCESSING", "VOIDED"])
def test_noneditable_history_rejected_without_partial_changes(status):
    pmo, _, project, quote = approved()
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="不可调整",
        delivery_scope="批次",
        amount="100",
        workflow_version=2,
        status=status,
        recorded_by_id=pmo.session["_auth_user_id"],
    )
    payload = plan(quote)
    payload["history"] = [{"batch_id": batch.pk, "target_amount": "50.00"}]
    response = post(pmo, f"{BASE}/projects/{project.pk}/quotation-amendments/preview", payload)
    assert response.status_code == 409
    batch.refresh_from_db()
    assert batch.amount == Decimal("100")


def test_duplicate_foreign_batch_terminal_project_and_old_patch_rejected():
    pmo, _, project, quote = approved()
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="批次",
        delivery_scope="批次",
        amount="100",
        workflow_version=2,
        recorded_by_id=pmo.session["_auth_user_id"],
    )
    payload = plan(quote)
    payload["history"] = [{"batch_id": batch.pk, "target_amount": "10.00"}] * 2
    path = f"{BASE}/projects/{project.pk}/quotation-amendments/preview"
    assert post(pmo, path, payload).status_code == 422
    payload["history"] = [{"batch_id": batch.pk + 999, "target_amount": "10.00"}]
    assert post(pmo, path, payload).status_code == 404
    assert (
        pmo.patch(
            f"{BASE}/quotations/{quote['quote_id']}",
            dict(version=quote["version"], unit_price="50.00"),
            content_type="application/json",
        ).status_code
        == 409
    )
    project.status = "CLOSED"
    project.save()
    assert post(pmo, path, plan(quote)).status_code in {403, 409}


def test_granular_exact_grants_scope_deny_and_revocation(settings):
    from django.core.exceptions import PermissionDenied
    from django.http import Http404

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation import services

    _, _, project, quote = approved()
    actor, person = create_ready_actor(settings, suffix="amend-pm")
    other, other_person = create_ready_actor(settings, suffix="amend-other")
    project.pm = person
    project.save()
    activate_granular_permissions()
    for p in (person, other_person):
        grant_operation(p, "annotation.view_project", "self")
        grant_operation(p, "annotation.view_quotation", "self")
        grant_operation(p, "annotation.change_quotation", "self")
    with pytest.raises(PermissionDenied):
        services.quotation_amendment_preview(actor, project.pk, plan(quote))
    permission = grant_operation(person, "annotation.request_quotation_amendment", "self")
    from modules.annotation.use_cases.file_access import project_file_access
    from modules.iam.models import PermissionScope

    PermissionScope.objects.filter(person=person, permission__codename="change_quotation").delete()

    assert project_file_access(actor, project.pk, purpose="PROFIT", write=True) == {
        "project_id": project.pk
    }
    for purpose in ("SIGNING", "EVIDENCE", "ACCEPTANCE"):
        with pytest.raises(PermissionDenied):
            project_file_access(actor, project.pk, purpose=purpose, write=True)
    from ninja.errors import HttpError

    from modules.integration.models import FileObject

    wrong_file = FileObject.objects.create(
        status="READY",
        project=project,
        uploader=actor,
        purpose="EVIDENCE",
        storage_key="wrong-purpose",
        original_name="evidence.png",
        content_type="image/png",
        size=1,
        checksum="a" * 64,
    )
    with pytest.raises(HttpError):
        services.quotation_amendment_preview(
            actor, project.pk, {**plan(quote), "profit_file_id": wrong_file.pk}
        )
    impact = services.quotation_amendment_preview(actor, project.pk, plan(quote))
    with pytest.raises(Http404):
        services.quotation_amendment_context(other, project.pk)
    deny = grant_operation(person, "annotation.request_quotation_amendment", "self", effect="deny")
    with pytest.raises(PermissionDenied):
        services.quotation_amendment_preview(actor, project.pk, plan(quote))
    deny.delete()
    permission.is_active = False
    permission.save()
    with pytest.raises(PermissionDenied):
        services.quotation_amendment_submit(
            actor,
            project.pk,
            {
                **plan(quote),
                "preview_fingerprint": impact["fingerprint"],
                "idempotency_key": "revoked",
            },
        )


def test_exact_conversion_and_pmo_bootstrap_do_not_implicitly_grant_amendments(settings):
    from django.contrib.auth.models import Group

    from granular_helpers import create_ready_actor
    from modules.iam.models import RoleProfile, User
    from modules.iam.use_cases.permission_conversion import mapped_operations
    from modules.iam.use_cases.project_authorization import initialize_pmo_policy

    codes = {
        "annotation.request_quotation_amendment",
        "annotation.review_quotation_amendment",
        "annotation.apply_quotation_amendment",
        "annotation.adjust_quotation_history",
        "annotation.resolve_quotation_adjustment",
    }
    for old in (
        "annotation.change_project",
        "annotation.manage_all_projects",
        "annotation.change_quotation",
        "annotation.review_quotation",
    ):
        assert not codes.intersection(code for code, _ in mapped_operations(old, "all", "allow"))
    for code in codes:
        assert mapped_operations(code, "all", "allow") == [(code, "all")]
    _, person = create_ready_actor(settings, suffix="pmo-policy")
    role = RoleProfile.objects.create(group=Group.objects.create(name="Policy PMO"))
    admin = User.objects.create(username="policy-admin", is_superuser=True)
    initialize_pmo_policy(department_id=person.organization_id, role_id=role.pk, actor=admin)
    assert not role.permissions.filter(codename__in=[code.split(".")[1] for code in codes]).exists()
    assert role.permissions.filter(codename="review_quotation").exists()


def test_amendment_proposal_snapshot_cannot_be_rewritten():
    from modules.annotation.models import QuotationAmendment

    pmo, _, project, quote = approved()
    response = submit(pmo, project, plan(quote), direct=True)
    assert response.status_code == 200, response.content
    row = QuotationAmendment.objects.get(pk=response.json()["id"])
    row.after = {"unit_price": "999"}
    with pytest.raises(ValueError):
        row.save()
    with pytest.raises(ValueError):
        QuotationAmendment.objects.filter(pk=row.pk).update(before={})
    with pytest.raises(ValueError):
        QuotationAmendment.objects.filter(pk=row.pk).update(project=project)


@pytest.mark.django_db(transaction=True)
def test_concurrent_direct_amendments_cannot_overwrite_each_other():
    from concurrent.futures import ThreadPoolExecutor

    from django.db import close_old_connections
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.iam.models import User

    pmo, _, project, quote = approved()
    actor_id = pmo.session["_auth_user_id"]
    payload = plan(quote)
    impact = preview(pmo, project, payload)

    def apply(key):
        close_old_connections()
        try:
            actor = User.objects.get(pk=actor_id)
            services.quotation_amendment_submit(
                actor,
                project.pk,
                {
                    **payload,
                    "direct": True,
                    "idempotency_key": key,
                    "preview_fingerprint": impact["fingerprint"],
                },
            )
            return 200
        except HttpError as error:
            return error.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(apply, ["concurrent-a", "concurrent-b"]))
    assert sorted(results) == [200, 409]
    assert ProjectQuote.objects.get(pk=quote["quote_id"]).version == quote["version"] + 1
