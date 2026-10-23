"""Final review regressions exercise persisted drafts and request-local queue authority."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_pmo_project_initiation import case as pmo_case
from tests.test_pmo_project_initiation import child_payload
from tests.test_pmo_quotation_policy_flows import prepare
from tests.test_quotation_permission_transition import CHILD, restriction, source
from tests.test_quotation_policies import decide, publish, task_for

from modules.annotation import services as annotation
from modules.annotation.models import ProjectInitiationRequest
from modules.annotation.subproject_queries import inheritance
from modules.approval import services as approvals
from modules.audit.models import BusinessOperation
from modules.iam import services as iam
from modules.iam.models import AuthorizationRevision, User

pytestmark = pytest.mark.django_db
case = pmo_case


@pytest.mark.parametrize("status", ["EDITING", "RETURNED", "WITHDRAWN", "SUBMITTED"])
def test_transition_inventory_contains_historical_pm_and_saved_pmo_children(case, status):
    f = case
    admin = User.objects.create(username="inventory-admin", is_superuser=True)
    preview = inheritance(f.parent)
    # A genuine pre-policy PM record; never bypass the current PMO create service gate.
    old = ProjectInitiationRequest.objects.create(
        actor=f.pm.user,
        responsible_pm=f.pm.person,
        project_type="SUBPROJECT",
        parent=f.parent,
        parent_version=f.parent.version,
        snapshot=preview["snapshot"] | {"project_name": "历史 PM 草稿"},
        inheritance_snapshot=preview,
        quotation={"pricing_method": "计件", "unit_price": "876543.21"},
        status=status,
        details={"entry_source": "CREATE", "initiation_entry": "PM"},
        idempotency_key=str(uuid4()),
    )
    saved = annotation.save_subproject_application(
        f.pmo.user, child_payload(f, pm_id=f.pm.person.pk)
    )
    assert saved["status"] == "EDITING"
    inventory = iam.preview_quotation_permission_transition(admin)
    assert inventory["counts"]["pending_child_applications"] == 2
    assert inventory["pending"]["child_applications"] == [
        dict(
            id=old.pk,
            status=status,
            version=old.version,
            actor_id=f.pm.user.pk,
            responsible_pm_id=f.pm.person.pk,
        ),
        dict(
            id=saved["id"],
            status="EDITING",
            version=saved["version"],
            actor_id=f.pmo.user.pk,
            responsible_pm_id=f.pm.person.pk,
        ),
    ]
    assert "876543.21" not in str(inventory) and "历史 PM 草稿" not in str(inventory)


@pytest.mark.parametrize("mutation", ["create", "update"])
def test_transition_rejects_real_editing_child_changes_without_grant_or_audit_writes(
    case, mutation
):
    f = case
    admin = User.objects.create(username="inventory-admin", is_superuser=True)
    _, binding = source(f.pm.person)
    payload = child_payload(f, pm_id=f.pm.person.pk)
    if mutation == "update":
        saved = annotation.save_subproject_application(f.pmo.user, payload)
        payload |= dict(
            application_id=saved["id"],
            version=saved["version"],
            project_name="更新后的草稿",
            idempotency_key=str(uuid4()),
        )
    preview = iam.preview_quotation_permission_transition(admin)
    changed = annotation.save_subproject_application(f.pmo.user, payload)
    assert changed["status"] == "EDITING"
    before_scopes = list(binding.scopes.order_by("pk").values())
    before_audits = list(BusinessOperation.objects.order_by("pk").values())
    before_revisions = list(AuthorizationRevision.objects.order_by("pk").values())
    with pytest.raises(HttpError, match="变化"):
        iam.apply_quotation_permission_transition(
            admin, preview["fingerprint"], [restriction("binding", binding.pk, CHILD)]
        )
    assert list(binding.scopes.order_by("pk").values()) == before_scopes
    assert list(BusinessOperation.objects.order_by("pk").values()) == before_audits
    assert list(AuthorizationRevision.objects.order_by("pk").values()) == before_revisions


def test_saved_review_child_accepts_relaxed_policy_and_exact_successful_replay(case):
    from modules.annotation.models import Project, ProjectQuote

    f = case
    prepare(f)
    saved = annotation.save_subproject_application(
        f.pmo.user, child_payload(f, pm_id=f.pm.person.pk)
    )
    assert saved["can_submit"] and not saved["can_direct_initiate"]
    admin = User.objects.get(username="flow-config")
    data = dict(
        version=1, mode="AUTHORIZED_BYPASS", person_ids=[], departments=[], reason="允许免审"
    )
    preview = approvals.preview_quotation_policy(admin, "SUBPROJECT_INITIAL", data)
    approvals.save_quotation_policy(
        admin, "SUBPROJECT_INITIAL", data | {"preview_token": preview["preview_token"]}
    )
    command = dict(version=saved["version"], idempotency_key=str(uuid4()))
    result = annotation.submit_subproject_application(f.pmo.user, saved["id"], command)
    assert result["status"] == "APPROVED" and result["project_id"]
    assert annotation.submit_subproject_application(f.pmo.user, saved["id"], command) == result
    assert Project.objects.filter(project_type="SUBPROJECT").count() == 1
    assert ProjectQuote.objects.filter(source_application_id=saved["id"]).count() == 1


def queue_case(f, kind):
    prepare(f, kind=kind)
    permission = Permission.objects.get(
        content_type__app_label="approval", codename="reassign_project_approval"
    )
    f.other.user.user_permissions.add(permission)
    grant_operation(f.other.person, "approval.reassign_project_approval")
    return SimpleNamespace(
        admin=User.objects.get(username="flow-config"),
        submitter=f.pmo.user,
        owner=f.pm.person,
        reviewer=f.other.user,
        person=f.other.person,
    )


@pytest.mark.parametrize(
    "kind", ["ORDINARY_QUOTATION", "SUBPROJECT_INITIAL", "QUOTATION_AMENDMENT"]
)
def test_reassignable_queue_sql_growth_and_authorized_pagination(case, kind):
    f = case
    c = queue_case(f, kind)
    decision = decide(c, kind)
    first = task_for(c, decision, suffix="-0")
    with CaptureQueriesContext(connection) as one:
        page = approvals.reassignable_project_tasks(f.other.user, limit=2)
    assert page["count"] == 1 and page["items"][0]["id"] == first.pk
    tasks = [first] + [task_for(c, decision, suffix=f"-{i}") for i in range(1, 5)]
    # Queue contains unreadable tasks too: all_except_self must filter before pagination.
    denied = SimpleNamespace(**(vars(c) | {"owner": f.other.person}))
    task_for(denied, decide(denied, kind), suffix="-unreadable-1")
    task_for(denied, decide(denied, kind), suffix="-unreadable-2")
    grant_operation(f.other.person, "annotation.view_quotation", "self", effect="deny")
    with CaptureQueriesContext(connection) as many:
        page = approvals.reassignable_project_tasks(f.other.user, offset=1, limit=2)
    assert page["count"] == 5
    assert [row["id"] for row in page["items"]] == [tasks[3].pk, tasks[2].pk]
    assert all(row["owner_person_id"] == f.pm.person.pk for row in page["items"])
    assert all(row["can_reassign"] and row["assignment_version"] == 1 for row in page["items"])
    assert all(row["candidates"][0]["user_id"] == f.other.user.pk for row in page["items"])
    print(f"queue SQL {kind}: one={len(one)}, seven={len(many)}")
    assert len(many) <= len(one) + 2
    # A separate request must reflect current authority, never a retained actor cache.
    grant_operation(f.other.person, "annotation.view_quotation", "all", effect="deny")
    assert approvals.reassignable_project_tasks(f.other.user)["count"] == 0


def test_reassignable_mixed_queue_excludes_invalid_bindings_and_uses_current_assignment(case):
    from modules.approval.models import ProjectTaskAssignment

    f = case
    c = queue_case(f, "ORDINARY_QUOTATION")
    tasks = [task_for(c, decide(c), suffix="-ordinary")]
    for kind in ("SUBPROJECT_INITIAL", "QUOTATION_AMENDMENT"):
        publish(c, kind=kind)
        tasks.append(task_for(c, decide(c, kind), suffix="-" + kind))
    assert approvals.reassignable_project_tasks(f.other.user)["count"] == 3
    child = tasks[1]
    # Assigned-only application reads are limited to the current frozen assignment.
    from modules.iam.models import BusinessPermissionCutover, PermissionScope

    if BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR":
        PermissionScope.objects.filter(
            person=f.other.person, permission__codename="view_application"
        ).update(scope="assigned")
        child.assignment_version = 2
        child.save(update_fields=["assignment_version"])
        ProjectTaskAssignment.objects.create(
            task=child, version=2, candidates=[], sources={}, actor=c.admin, reason="重新分派"
        )
        page = approvals.reassignable_project_tasks(f.other.user)
        assert page["count"] == 2 and child.pk not in [row["id"] for row in page["items"]]
    else:
        child.instance.current_round = 2
        child.instance.save(update_fields=["current_round"])
    ordinary, amendment = tasks[0], tasks[2]
    ordinary.instance.object_type = "quotation_amendment"
    ordinary.instance.save(update_fields=["object_type"])
    amendment.initiator = f.pm.user
    amendment.save(update_fields=["initiator"])
    assert approvals.reassignable_project_tasks(f.other.user)["count"] == 0


def test_reassignable_child_requires_quote_read_and_existing_legacy_reviewer_qualification(case):
    from tests.test_pmo_project_initiation import grant

    from modules.iam.models import BusinessPermissionCutover

    f = case
    c = queue_case(f, "SUBPROJECT_INITIAL")
    task_for(c, decide(c, "SUBPROJECT_INITIAL"), suffix="-qualification")
    f.pm.user.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="approval", codename="reassign_project_approval"
        )
    )
    grant_operation(f.pm.person, "approval.reassign_project_approval")
    assert approvals.reassignable_project_tasks(f.pm.user)["count"] == 0
    for code in ("view_project", "view_application", "view_quotation"):
        grant(f.pm.user, f.pm.person, code)
    granular = BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR"
    # All-scoped application read permits the granular manager, but does not
    # replace the pre-existing LEGACY PMO qualification gate.
    assert approvals.reassignable_project_tasks(f.pm.user)["count"] == (1 if granular else 0)
    grant_operation(f.pm.person, "annotation.view_quotation", "all", effect="deny")
    assert approvals.reassignable_project_tasks(f.pm.user)["count"] == 0
