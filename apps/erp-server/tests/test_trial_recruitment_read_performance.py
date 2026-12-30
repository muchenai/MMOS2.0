"""Real reads must keep SQL bounded while retaining trial and recruitment decisions."""

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests import test_granular_project_operations as granular_projects

from granular_helpers import bind_project_pmo, grant_operation
from modules.annotation import services
from modules.annotation.models import Project, ProjectTrial
from modules.annotation.use_cases.trials import _trial_result
from modules.hr import services as hr_services
from modules.hr.models import RecruitmentDemand, RecruitmentDemandPerson
from modules.iam.models import BusinessPermissionCutover, LoginGrant, User

pytestmark = pytest.mark.django_db
ctx = granular_projects.ctx


def _permissions(ctx, mode):
    bind_project_pmo(ctx.person)
    if mode == "LEGACY":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
        ctx.actor.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="annotation",
                codename__in=["view_project", "change_project", "manage_all_projects"],
            )
        )
    else:
        for code in (
            "view_project",
            "view_trial",
            "record_trial_result",
            "complete_trial_retrospective",
        ):
            grant_operation(ctx.person, "annotation." + code, "all")


def _trial_clone(ctx, index, *, project_status, trial_status):
    project = Project.objects.create(
        project_code=f"READ-TRIAL-{index}",
        project_name=f"Read trial {index}",
        customer=ctx.customer,
        requirement=ctx.requirement,
        pm=ctx.person,
        is_legacy=False,
        status=project_status,
    )
    return ProjectTrial.objects.create(project=project, status=trial_status)


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize(
    ("project_status", "trial_status", "record", "complete"),
    [("TRIAL", "IN_PROGRESS", True, False), ("RETROSPECTIVE", "RETROSPECTIVE", False, True)],
)
def test_active_trial_page_queries_do_not_grow_per_permission(
    ctx, mode, project_status, trial_status, record, complete
):
    # Moving permission evaluation back into each row would add four IAM evaluations.
    _permissions(ctx, mode)
    Project.objects.filter(pk=ctx.project.pk).update(status=project_status)
    ProjectTrial.objects.filter(pk=ctx.trial.pk).update(status=trial_status)
    with CaptureQueriesContext(connection) as queries:
        single = services.trials(ctx.actor, limit=1, status=trial_status)
    baseline = len(queries)
    extra = [
        _trial_clone(ctx, i, project_status=project_status, trial_status=trial_status)
        for i in range(4)
    ]
    with CaptureQueriesContext(connection) as queries:
        page = services.trials(ctx.actor, limit=5, status=trial_status)
    print(f"trial {mode}/{trial_status}: one={baseline}, five={len(queries)}")
    assert single["count"] == 1
    assert page["count"] == 5
    assert [row["trial_id"] for row in page["items"]] == [
        *(trial.pk for trial in reversed(extra)),
        ctx.trial.pk,
    ]
    assert [
        (row["can_record_result"], row["can_complete_retrospective"]) for row in page["items"]
    ] == [
        (record, complete),
        (record, complete),
        (record, complete),
        (record, complete),
        (record, complete),
    ]
    assert len(queries) <= baseline + 1
    assert len(queries) <= 40


def _demand(ctx, index, *, confirmed=0, dispatch_status="FAILED", demand_type="EXECUTION"):
    row = RecruitmentDemand.objects.create(
        project=ctx.project,
        initiation_application=ctx.application,
        trial=ctx.trial if demand_type == "TRIAL" else None,
        requested_by=ctx.actor,
        demand_type=demand_type,
        headcount=3,
        requirement_text=f"需求 {index}",
        status="PROCESSING" if confirmed else "DRAFT",
        dispatch_status=dispatch_status,
        idempotency_key=f"read-demand-{index}",
    )
    for person in [ctx.person, ctx.other_person][:confirmed]:
        RecruitmentDemandPerson.objects.create(
            demand=row,
            person=person,
            result_key=f"confirmed-{person.pk}",
            result_hash="f" * 64,
            confirmed_at=timezone.now(),
        )
    return row


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_historical_execution_demand_counts_have_bounded_queries(ctx, mode):
    # Per-demand .count() would make reading five rows more costly.
    _permissions(ctx, mode)
    Project.objects.filter(pk=ctx.project.pk).update(status="OPERATING")
    first = _demand(ctx, 0, confirmed=2)
    with CaptureQueriesContext(connection) as queries:
        single = services.execution_recruitment_demands(ctx.actor, ctx.project.pk)
    baseline = len(queries)
    extra = [_demand(ctx, i, confirmed=i % 3) for i in range(1, 5)]
    _demand(ctx, 5, confirmed=2, demand_type="TRIAL")
    with CaptureQueriesContext(connection) as queries:
        page = services.execution_recruitment_demands(ctx.actor, ctx.project.pk)
    print(f"recruitment {mode}: one={baseline}, five={len(queries)}")
    assert single[0]["confirmed_count"] == 2
    assert [row["demand_id"] for row in page] == [*(row.pk for row in reversed(extra)), first.pk]
    assert [row["confirmed_count"] for row in page] == [1, 0, 2, 1, 2]
    assert all(row["can_retry"] is False for row in page)
    assert [row["demand_type"] for row in page] == ["EXECUTION"] * 5
    assert len(queries) <= baseline + 1
    assert len(queries) <= 40


def test_trial_detail_keeps_independent_buttons_with_bounded_queries(ctx):
    bind_project_pmo(ctx.person)
    for code in ("view_project", "view_trial", "record_trial_result", "request_trial_recruitment"):
        grant_operation(ctx.person, "annotation." + code, "self")
    with CaptureQueriesContext(connection) as queries:
        result = services.trial_detail(ctx.actor, ctx.project.pk)
    print(f"trial detail granular: {len(queries)}")
    assert result["can_record_result"] is True
    assert result["can_request_recruitment"] is False
    assert result["can_request_secondment"] is False
    assert result["can_request_recommendation"] is False
    assert result["can_correct_result"] is False
    assert len(queries) <= 40


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize(
    ("project_status", "trial_status", "record", "start", "complete", "correct"),
    [
        ("TRIAL", "IN_PROGRESS", True, False, False, False),
        ("TRIAL_FAILED", "RETROSPECTIVE", False, True, False, True),
        ("RETROSPECTIVE", "RETROSPECTIVE", False, False, True, True),
        ("QUOTING", "SUCCEEDED", False, False, False, True),
        ("ENDED", "FAILED", False, False, False, False),
    ],
)
def test_trial_detail_matches_original_projection_across_active_and_closed_states(
    ctx, mode, project_status, trial_status, record, start, complete, correct
):
    # A snapshot must preserve all fields and PMO-only LEGACY actions in each state.
    _permissions(ctx, mode)
    if mode == "GRANULAR":
        for code in ("start_trial_retrospective", "correct_trial_result"):
            grant_operation(ctx.person, "annotation." + code, "self")
    Project.objects.filter(pk=ctx.project.pk).update(status=project_status)
    ProjectTrial.objects.filter(pk=ctx.trial.pk).update(
        status=trial_status, failure_reason="复核材料", material_url="https://example.test/trial"
    )
    original = ProjectTrial.objects.select_related("project").get(pk=ctx.trial.pk)
    expected = _trial_result(original, ctx.actor)
    result = services.trial_detail(ctx.actor, ctx.project.pk)
    assert result == expected
    assert (
        result["can_record_result"],
        result["can_start_retrospective"],
        result["can_complete_retrospective"],
        result["can_correct_result"],
    ) == (record, start, complete, correct)
    assert result["failure_reason"] == "复核材料"
    assert result["material_url"] == "https://example.test/trial"


def test_read_button_cannot_authorize_a_later_trial_write_after_revocation(ctx):
    bind_project_pmo(ctx.person)
    for code in ("view_project", "view_trial"):
        grant_operation(ctx.person, "annotation." + code, "self")
    record = grant_operation(ctx.person, "annotation.record_trial_result", "self")
    assert services.trial_detail(ctx.actor, ctx.project.pk)["can_record_result"] is True
    record.delete()
    with pytest.raises(PermissionDenied):
        services.record_trial_result(ctx.actor, ctx.trial.pk, {"version": 1, "result": "SUCCESS"})
    ctx.trial.refresh_from_db()
    assert (ctx.trial.status, ctx.trial.result, ctx.trial.version) == ("IN_PROGRESS", "", 1)


def test_recruitment_counts_preserve_empty_sent_and_not_configured_demands(ctx):
    _permissions(ctx, "GRANULAR")
    Project.objects.filter(pk=ctx.project.pk).update(status="OPERATING")
    _demand(ctx, 0, confirmed=2, dispatch_status="SENT")
    _demand(ctx, 1, dispatch_status="NOT_CONFIGURED")
    assert [
        (row["confirmed_count"], row["can_retry"])
        for row in services.execution_recruitment_demands(ctx.actor, ctx.project.pk)
    ] == [(0, False), (2, False)]
    assert [
        row["confirmed_count"] for row in hr_services.execution_recruitment_demands(ctx.project.pk)
    ] == [0, 2]


@pytest.mark.parametrize("revoke", ["deny", "login", "inactive"])
def test_next_trial_and_recruitment_reads_recheck_same_actor_identity(ctx, revoke):
    _permissions(ctx, "GRANULAR")
    assert services.trials(ctx.actor)["count"] == 1
    assert services.execution_recruitment_demands(ctx.actor, ctx.project.pk) == []
    if revoke == "deny":
        grant_operation(ctx.person, "annotation.view_project", "all", effect="deny")
    elif revoke == "login":
        LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    else:
        User.objects.filter(pk=ctx.actor.pk).update(is_active=False)
    for read in (
        lambda: services.trials(ctx.actor),
        lambda: services.trial_detail(ctx.actor, ctx.project.pk),
        lambda: services.execution_recruitment_demands(ctx.actor, ctx.project.pk),
    ):
        with pytest.raises(PermissionDenied):
            read()


def test_trial_and_execution_history_recheck_project_scope(ctx):
    bind_project_pmo(ctx.person)
    view = grant_operation(ctx.person, "annotation.view_project", "self")
    trial_view = grant_operation(ctx.person, "annotation.view_trial", "self")
    record = grant_operation(ctx.person, "annotation.record_trial_result", "self")
    other = _trial_clone(ctx, 1, project_status="TRIAL", trial_status="IN_PROGRESS")
    Project.objects.filter(pk=other.project_id).update(pm=ctx.other_person)
    assert services.trials(ctx.actor)["count"] == 1
    assert services.trials(ctx.actor)["items"][0]["can_record_result"] is True
    record.delete()
    assert services.trials(ctx.actor)["items"][0]["can_record_result"] is False
    view.scope = "all"
    view.save()
    own_denial = grant_operation(ctx.person, "annotation.view_project", "self", effect="deny")
    trial_view.scope = "all"
    trial_view.save()
    assert [row["trial_id"] for row in services.trials(ctx.actor)["items"]] == [other.pk]
    with pytest.raises(Http404):
        services.trial_detail(ctx.actor, ctx.project.pk)
    _demand(ctx, 0)
    with pytest.raises(Http404):
        services.execution_recruitment_demands(ctx.actor, ctx.project.pk)
    own_denial.delete()
    view.scope = "self"
    view.save()
    assert len(services.execution_recruitment_demands(ctx.actor, ctx.project.pk)) == 1
    with pytest.raises(Http404):
        services.execution_recruitment_demands(ctx.actor, other.project_id)


def test_execution_recruitment_demands_allows_assigned_members_with_recruitment_read(ctx):
    demand = _demand(ctx, 0, confirmed=1, dispatch_status="SENT")
    grant_operation(ctx.other_person, "annotation.view_project", "self")
    role = ctx.project.role_assignments.create(role="QA", person=ctx.other_person)

    rows = services.execution_recruitment_demands(ctx.other, ctx.project.pk)
    assert [row["demand_id"] for row in rows] == [demand.pk]
    assert rows[0]["requirement_text"] == "" and rows[0]["error_code"] == ""
    assert rows[0]["confirmed_count"] == 1

    grant_operation(ctx.person, "annotation.delegate_project_member_recruitment", "self")
    role.permission_overrides = {"recruitment_read": False, "recruitment": True}
    role.save(update_fields=["permission_overrides"])
    with pytest.raises(PermissionDenied):
        services.execution_recruitment_demands(ctx.other, ctx.project.pk)
