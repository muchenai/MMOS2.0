"""REQ-0039 计件项目报价人效：报价当次值、项目当前值、维护权限与计价方式切换。"""

from decimal import Decimal
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation
from tests.test_pmo_quotation_policy_flows import case as policy_case
from tests.test_pmo_quotation_policy_flows import ordinary_quote, prepare

from modules.annotation import services
from modules.annotation.models import Project, ProjectQuote
from modules.annotation.tests import test_rev7_subprojects as rev7_foundation
from modules.annotation.use_cases.quotations import quotation_fingerprint, quote_snapshot
from modules.approval.models import ApprovalTask
from modules.audit.models import BusinessOperation
from modules.iam.models import PermissionScope

pytestmark = pytest.mark.django_db

subproject_fixture = rev7_foundation.subproject_fixture
review_fixture = rev7_foundation.review_fixture
rev7 = rev7_foundation.rev7
case = policy_case

# The shared foundations also run LEGACY; this requirement is verified in GRANULAR only.
granular_rev7 = pytest.mark.parametrize("subproject_fixture", ["GRANULAR"], indirect=True)
granular_case = pytest.mark.parametrize("case", ["GRANULAR"], indirect=True)


def allow(person, *codes, scope="all"):
    """Widen an existing allow grant or add one, without duplicating the person's rows."""
    for code in codes:
        app, codename = code.split(".")
        rows = PermissionScope.objects.filter(
            person=person,
            effect="allow",
            permission__content_type__app_label=app,
            permission__codename=codename,
        )
        if not rows.update(scope=scope):
            grant_operation(person, code, scope)


@pytest.fixture
def pmo(rev7):
    """Rev7 PMO who quotes, maintains project basics and corrects quotes in every project."""
    allow(
        rev7.person,
        "annotation.perform_project_quotation",
        "annotation.view_project",
        "annotation.view_quotation",
        "annotation.change_quotation",
        "annotation.edit_project_basics",
        "annotation.apply_quotation_amendment",
    )
    return rev7


def waiting_project(f, name):
    draft = f.save(project_name=name, quotation=None, idempotency_key=f"draft-{uuid4()}")
    approved = services.direct_initiate_subproject_application(
        f.creator, draft["id"], rev7_foundation.command(draft)
    )
    return Project.objects.get(pk=approved["project_id"])


def quote(f, project, *, method="计件", efficiency=None, submit=True, **extra):
    data = {
        "project_id": project.pk,
        "idempotency_key": str(uuid4()),
        "submit": submit,
        "pricing_method": method,
        "unit_price": "3",
        **extra,
    }
    if efficiency is not None:
        data["quoted_efficiency"] = efficiency
    return services.quotation_create(f.creator, data)


def current(project):
    project.refresh_from_db()
    return project.quoted_efficiency


def edit(actor, project, **changes):
    project.refresh_from_db()
    return services.update_project(actor, project.pk, {"version": project.version, **changes})


def amend(f, project, quote_id, method, *, price="4"):
    detail = services.quotation_detail(f.creator, quote_id)
    payload = dict(
        version=detail["version"],
        pricing_method=method,
        unit_price=price,
        reason="调整计价方式",
        history=[],
    )
    preview = services.quotation_amendment_preview(f.creator, project.pk, payload)
    return services.quotation_amendment_submit(
        f.creator,
        project.pk,
        payload
        | {
            "preview_fingerprint": preview["fingerprint"],
            "idempotency_key": str(uuid4()),
            "direct": True,
        },
    )


def amount(value):
    return None if value is None else Decimal(value)


def efficiency_changes(project):
    rows = BusinessOperation.objects.filter(
        action="project.updated", object_type="project", object_id=project.pk
    ).order_by("pk")
    return [
        (amount(row.before.get("quoted_efficiency")), amount(row.after.get("quoted_efficiency")))
        + (row.reason,)
        for row in rows
        if amount(row.before.get("quoted_efficiency")) != amount(row.after.get("quoted_efficiency"))
    ]


@granular_rev7
def test_piecework_quote_sets_project_value_and_pmo_maintains_it(pmo):
    f = pmo
    project = waiting_project(f, "计件人效项目")
    result = quote(f, project, efficiency="15.5")
    assert result["status"] == "SUCCEEDED"
    assert result["quoted_efficiency_visible"] is True
    assert amount(result["quoted_efficiency"]) == Decimal("15.5")
    assert current(project) == Decimal("15.5")
    detail = services.project_detail(f.creator, project.pk)
    assert detail["quoted_efficiency_visible"] is True
    assert detail["quoted_efficiency"] == Decimal("15.5")
    assert "quoted_efficiency" in detail["editable_fields"]

    tasks = ApprovalTask.objects.count()
    edit(f.creator, project, quoted_efficiency="20")
    assert current(project) == Decimal("20")
    edit(f.creator, project, quoted_efficiency=None)
    assert current(project) is None
    assert services.project_detail(f.creator, project.pk)["quoted_efficiency"] is None
    edit(f.creator, project, quoted_efficiency="12.5")
    edit(f.creator, project, terminal="平台B")
    assert current(project) == Decimal("12.5")
    assert ApprovalTask.objects.count() == tasks
    assert [change[:2] for change in efficiency_changes(project)] == [
        (Decimal("15.5"), Decimal("20")),
        (Decimal("20"), None),
        (None, Decimal("12.5")),
    ]
    original = services.quotation_detail(f.creator, result["quote_id"])
    assert original["quoted_efficiency"] == Decimal("15.5")


@granular_rev7
def test_drafts_and_blank_submission_leave_project_empty(pmo):
    f = pmo
    project = waiting_project(f, "人效草稿项目")
    draft = quote(f, project, efficiency="15", submit=False)
    assert draft["status"] == "DRAFT"
    assert amount(draft["quoted_efficiency"]) == Decimal("15")
    assert current(project) is None

    draft = services.quotation_update(
        f.creator, draft["quote_id"], {"version": draft["version"], "pricing_method": "包天"}
    )
    assert draft["quoted_efficiency"] is None and draft["quoted_efficiency_visible"] is False
    with pytest.raises(HttpError) as error:
        services.quotation_update(
            f.creator,
            draft["quote_id"],
            {"version": draft["version"], "pricing_method": "包天", "quoted_efficiency": "15"},
        )
    assert error.value.status_code == 422
    draft = services.quotation_update(
        f.creator, draft["quote_id"], {"version": draft["version"], "pricing_method": "计件"}
    )
    # Switching back to 计件 never restores the earlier draft value.
    assert draft["quoted_efficiency"] is None and draft["quoted_efficiency_visible"] is True

    submitted = services.quotation_submit(
        f.creator, draft["quote_id"], {"version": draft["version"], "idempotency_key": "blank"}
    )
    assert submitted["status"] == "SUCCEEDED"
    assert current(project) is None
    detail = services.project_detail(f.creator, project.pk)
    assert detail["quoted_efficiency_visible"] is True and detail["quoted_efficiency"] is None


@granular_rev7
def test_non_piecework_projects_hide_and_reject_efficiency(pmo):
    f = pmo
    project = waiting_project(f, "包天人效项目")
    with pytest.raises(HttpError) as error:
        quote(f, project, method="包天", efficiency="15")
    assert error.value.status_code == 422
    result = quote(f, project, method="包天")
    assert result["status"] == "SUCCEEDED" and result["quoted_efficiency_visible"] is False
    detail = services.project_detail(f.creator, project.pk)
    assert detail["quoted_efficiency_visible"] is False and detail["quoted_efficiency"] is None
    assert "quoted_efficiency" not in detail["editable_fields"]
    with pytest.raises(HttpError) as error:
        edit(f.creator, project, quoted_efficiency="15")
    assert error.value.status_code == 409
    assert current(project) is None


@granular_rev7
@pytest.mark.parametrize("value", ["0", "-1", "十五", "15件", "1.1234567", "1234567890123"])
def test_invalid_efficiency_is_rejected_on_quote_and_project(pmo, value):
    f = pmo
    project = waiting_project(f, "人效校验项目")
    with pytest.raises(HttpError) as error:
        quote(f, project, efficiency=value, submit=False)
    assert error.value.status_code == 422
    quote(f, project, efficiency="15")
    logged = BusinessOperation.objects.filter(object_type="project", object_id=project.pk).count()
    with pytest.raises(HttpError) as error:
        edit(f.creator, project, quoted_efficiency=value)
    assert error.value.status_code == 422
    assert current(project) == Decimal("15")
    assert (
        BusinessOperation.objects.filter(object_type="project", object_id=project.pk).count()
        == logged
    )


@granular_rev7
def test_precision_matches_unit_price(pmo):
    f = pmo
    project = waiting_project(f, "人效精度项目")
    result = quote(f, project, efficiency="123456789012.123456")
    assert amount(result["quoted_efficiency"]) == Decimal("123456789012.123456")
    edit(f.creator, project, quoted_efficiency="0.000001")
    assert current(project) == Decimal("0.000001")


@granular_rev7
def test_leaving_piecework_clears_project_but_keeps_original_quote(pmo):
    f = pmo
    project = waiting_project(f, "人效切换项目")
    original = quote(f, project, efficiency="15")
    edit(f.creator, project, quoted_efficiency="12.5")

    amend(f, project, original["quote_id"], "包天", price="100")
    assert current(project) is None
    detail = services.project_detail(f.creator, project.pk)
    assert detail["quoted_efficiency_visible"] is False
    assert "quoted_efficiency" not in detail["editable_fields"]
    amended = services.quotation_detail(f.creator, original["quote_id"])
    assert amended["pricing_method"] == "包天"
    assert amended["quoted_efficiency_visible"] is True
    assert amended["quoted_efficiency"] == Decimal("15")
    cleared = efficiency_changes(project)[-1]
    assert cleared[:2] == (Decimal("12.5"), None)
    assert "计价方式由计件改为包天" in cleared[2]

    amend(f, project, original["quote_id"], "计件", price="3")
    assert current(project) is None
    detail = services.project_detail(f.creator, project.pk)
    assert detail["quoted_efficiency_visible"] is True and detail["quoted_efficiency"] is None
    edit(f.creator, project, quoted_efficiency="18")
    assert current(project) == Decimal("18")
    assert services.quotation_detail(f.creator, original["quote_id"])["quoted_efficiency"] == (
        Decimal("15")
    )


@granular_rev7
def test_responsible_pm_reads_but_cannot_change_efficiency(pmo, settings):
    f = pmo
    project = waiting_project(f, "PM只读人效项目")
    original = quote(f, project, efficiency="15")
    pm_user, pm_person = create_ready_actor(settings, suffix="efficiency-pm")
    Project.objects.filter(pk=project.pk).update(pm=pm_person)
    for code in ("view_project", "update_project_progress", "view_quotation"):
        grant_operation(pm_person, "annotation." + code, "self")

    detail = services.project_detail(pm_user, project.pk)
    assert detail["quoted_efficiency_visible"] is True
    assert detail["quoted_efficiency"] == Decimal("15")
    assert "remarks" in detail["editable_fields"]
    assert "quoted_efficiency" not in detail["editable_fields"]
    edit(pm_user, project, remarks="PM 更新备注")
    with pytest.raises(HttpError) as error:
        edit(pm_user, project, quoted_efficiency="20")
    assert error.value.status_code == 403
    assert "没有权限修改该项目的报价人效" in str(error.value)
    assert current(project) == Decimal("15")
    assert services.quotation_detail(pm_user, original["quote_id"])["quoted_efficiency"] == (
        Decimal("15")
    )


@granular_rev7
def test_outsider_cannot_read_or_write_efficiency(pmo, settings):
    f = pmo
    project = waiting_project(f, "范围外人效项目")
    original = quote(f, project, efficiency="15")
    outsider, _ = create_ready_actor(settings, suffix="efficiency-outsider")
    with pytest.raises((PermissionDenied, Http404)):
        services.project_detail(outsider, project.pk)
    with pytest.raises((PermissionDenied, Http404)):
        services.quotation_detail(outsider, original["quote_id"])
    with pytest.raises((PermissionDenied, Http404, HttpError)):
        edit(outsider, project, quoted_efficiency="20")
    assert current(project) == Decimal("15")


@granular_rev7
def test_same_customer_projects_keep_independent_values(pmo):
    f = pmo
    first = waiting_project(f, "人效项目甲")
    second = waiting_project(f, "人效项目乙")
    quote(f, first, efficiency="15")
    quote(f, second, efficiency="15")
    edit(f.creator, first, quoted_efficiency="20")
    assert (current(first), current(second)) == (Decimal("20"), Decimal("15"))
    assert efficiency_changes(second) == []


@granular_rev7
def test_initiation_piecework_quote_starts_empty_for_pmo_to_fill(pmo):
    f = pmo
    draft = f.draft()
    approved = services.direct_initiate_subproject_application(
        f.creator, draft["id"], rev7_foundation.command(draft)
    )
    project = Project.objects.get(pk=approved["project_id"])
    detail = services.project_detail(f.creator, project.pk)
    assert detail["quoted_efficiency_visible"] is True and detail["quoted_efficiency"] is None
    edit(f.creator, project, quoted_efficiency="15")
    assert current(project) == Decimal("15")


@granular_rev7
def test_create_replay_with_efficiency_is_idempotent(pmo):
    f = pmo
    project = waiting_project(f, "人效幂等项目")
    data = {
        "project_id": project.pk,
        "idempotency_key": "efficiency-replay",
        "submit": True,
        "pricing_method": "计件",
        "unit_price": "3",
        "quoted_efficiency": "15",
    }
    first = services.quotation_create(f.creator, data)
    assert services.quotation_create(f.creator, data)["quote_id"] == first["quote_id"]
    with pytest.raises(HttpError) as error:
        services.quotation_create(f.creator, data | {"quoted_efficiency": "16"})
    assert error.value.status_code == 409


@granular_case
@pytest.mark.parametrize("clear_first", [False, True])
def test_returned_quote_replay_distinguishes_clearing_from_inheriting(case, clear_first):
    f = case
    prepare(f, kind="ORDINARY_QUOTATION")
    original = ordinary_quote(f) | {"quoted_efficiency": "15"}
    first = services.quotation_create(f.pmo.user, original)
    services.quotation_review(
        f.other.user,
        first["quote_id"],
        {"version": first["version"], "decision": "RETURN", "reason": "单价需复核"},
    )
    inherit = {
        "project_id": f.parent.pk,
        "pricing_method": "计件",
        "unit_price": "3",
        "submit": True,
        "idempotency_key": str(uuid4()),
    }
    clear = inherit | {"quoted_efficiency": None}
    request, changed = (clear, inherit) if clear_first else (inherit, clear)
    second = services.quotation_create(f.pmo.user, request)
    assert amount(second["quoted_efficiency"]) == (None if clear_first else Decimal("15"))
    assert services.quotation_create(f.pmo.user, request) == second
    with pytest.raises(HttpError) as error:
        services.quotation_create(f.pmo.user, changed)
    assert error.value.status_code == 409
    assert ProjectQuote.objects.filter(project=f.parent).count() == 2


@granular_case
def test_review_flow_writes_project_only_after_approval(case):
    """Old-flow projects keep review: pending and returned rounds never reach the project."""
    f = case
    prepare(f, kind="ORDINARY_QUOTATION")
    first = services.quotation_create(f.pmo.user, ordinary_quote(f) | {"quoted_efficiency": "15"})
    assert first["status"] == "SUBMITTED"
    assert current(f.parent) is None
    returned = services.quotation_review(
        f.other.user,
        first["quote_id"],
        {"version": first["version"], "decision": "RETURN", "reason": "单价需复核"},
    )
    assert returned["status"] == "RETURNED"
    assert current(f.parent) is None

    second = services.quotation_create(
        f.pmo.user,
        {
            "project_id": f.parent.pk,
            "pricing_method": "计件",
            "unit_price": "2",
            "quoted_efficiency": "18",
            "submit": True,
            "idempotency_key": str(uuid4()),
        },
    )
    assert second["status"] == "SUBMITTED" and second["round"] == 2
    assert current(f.parent) is None
    approved = services.quotation_review(
        f.other.user, second["quote_id"], {"version": second["version"], "decision": "APPROVE"}
    )
    assert approved["status"] == "SUCCEEDED"
    assert current(f.parent) == Decimal("18")
    rounds = [
        services.quotation_detail(f.pmo.user, row["quote_id"])["quoted_efficiency"]
        for row in (first, second, first)
    ]
    assert rounds == [Decimal("15"), Decimal("18"), Decimal("15")]


def test_empty_efficiency_keeps_pre_upgrade_receipts_and_snapshots():
    payload = {
        "project_id": 1,
        "pricing_method": "计件",
        "unit_price": "3",
        "submit": True,
        "idempotency_key": "receipt",
    }
    assert quotation_fingerprint(payload | {"quoted_efficiency": None}) == (
        quotation_fingerprint(payload)
    )
    assert quotation_fingerprint(payload | {"quoted_efficiency": Decimal("15")}) != (
        quotation_fingerprint(payload)
    )
    row = ProjectQuote(pricing_method="计件", unit_price=Decimal("3"), details={})
    assert "quoted_efficiency" not in quote_snapshot(row)
    row.quoted_efficiency = Decimal("15.5")
    assert quote_snapshot(row)["quoted_efficiency"] == "15.5"
