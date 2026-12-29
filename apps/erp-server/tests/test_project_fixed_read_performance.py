"""Fixed project reads reuse same-call authorization and remain fresh next call."""

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from tests.test_quotations import setup_quote

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import ProjectInitiationRequest, ProjectQuote
from modules.annotation.use_cases.access import project_result
from modules.annotation.use_cases.project_notifications import (
    notification_list,
    output_configuration,
)
from modules.annotation.use_cases.project_people import project_people_options
from modules.annotation.use_cases.quotation_queries import quotation_result
from modules.hr.models import Person
from modules.iam.models import User

pytestmark = pytest.mark.django_db

# iam evaluation_context reads Feishu identities exactly once per IAM evaluation;
# a second occurrence means the read rebuilt authorization.
IAM_EVALUATION_MARKER = '"iam_feishuidentity"'
READ_BUDGET = 30
# Reads whose one IAM evaluation plus required data exceeds the shared budget.
# GRANULAR IAM evaluation is 18 SQL (cutover, user, person link, evaluation
# context, explanation, project policy, active person).
READ_BUDGETS = {
    # 18 IAM + 6 live company-assignment qualification for rev7 quotation
    # responsibility (identity.quotation_assignment) + 1 quotation policy
    # projection + 11 project/source/quote/history/event rows.
    ("quote", "GRANULAR"): 36,
    ("context", "GRANULAR"): 36,
    # 18 IAM + 14 data: role people, member permissions, customer profile and
    # contacts, quotation (2) and signing summaries, progress (4), execution plan,
    # requirement and customer names.
    ("project_response", "GRANULAR"): 32,
}


@pytest.fixture
def fixed_read(settings, request):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    pmo, _, project, trial, _ = setup_quote()
    actor = User.objects.get(pk=pmo.session["_auth_user_id"])
    grants = {}
    if request.param == "GRANULAR":
        actor, person = create_ready_actor(settings, suffix="fixed-read")
        project.pm = person
        project.save(update_fields=["pm"])
        activate_granular_permissions()
        for code in (
            "view_project",
            "view_project_history",
            "view_quotation",
            "change_quotation",
            "view_application",
            "edit_project_basics",
            "manage_project_output_configuration",
            "view_project_output_configuration",
            "view_project_notifications",
        ):
            grants[code] = grant_operation(person, "annotation." + code, "self")
    quote = ProjectQuote.objects.create(
        project=project,
        round=1,
        is_legacy=False,
        status="DRAFT",
        created_by=actor,
        trial_result_revision=trial.result_revisions.get(revision=1),
        idempotency_key="fixed-read",
        details={"source": {"fixture": "frozen"}},
    )
    application = ProjectInitiationRequest.objects.get(project=project)
    application.responsible_pm = project.pm
    application.save(update_fields=["responsible_pm"])
    Person.objects.create(
        employee_no="FIXED-OPTION",
        name="可选人员",
        person_type="INTERNAL",
        employment_status="EMPLOYED",
    )
    return actor, project, quote, grants


@pytest.mark.parametrize("fixed_read", ["LEGACY", "GRANULAR"], indirect=True)
@pytest.mark.parametrize(
    "path",
    [
        "quote",
        "context",
        "history",
        "output",
        "overview",
        "summary",
        "notifications",
        "people",
        "project_response",
    ],
)
def test_fixed_reads_have_one_authorization_budget(fixed_read, path, request):
    actor, project, quote, _ = fixed_read
    mode = request.node.callspec.params["fixed_read"]
    if path == "people" and mode == "GRANULAR":
        progress = grant_operation(project.pm, "annotation.update_project_progress", "self")
    calls = {
        "quote": lambda: services.quotation_detail(actor, quote.pk),
        "context": lambda: services.quotation_context(actor, project.pk),
        "history": lambda: services.project_history(actor, project.pk),
        "output": lambda: output_configuration(actor, project.pk),
        "overview": lambda: services.project_overview(actor),
        "summary": lambda: services.project_overview_summary(actor),
        "notifications": lambda: notification_list(actor),
        "people": lambda: project_people_options(actor, project.pk),
        "project_response": lambda: project_result(actor, project),
    }
    with CaptureQueriesContext(connection) as queries:
        result = calls[path]()
    print(f"Fixed read {path}: {len(queries)} SQL")
    assert sum(IAM_EVALUATION_MARKER in query["sql"] for query in queries) == 1
    assert len(queries) <= READ_BUDGETS.get((path, mode), READ_BUDGET)
    if path == "quote":
        assert result == quotation_result(actor, quote, project)
        assert result["source"] == {"fixture": "frozen"}
    elif path == "context":
        assert result["latest_quote"] == quotation_result(actor, quote, project)
        assert result["history"] == result["latest_quote"]["history"]
        assert result["capabilities"] == result["latest_quote"]["capabilities"]
    elif path == "output":
        assert result["project_id"] == project.pk
        assert result["status"] == "UNCONFIGURED"
        assert result["sync_ready"] is False

    elif path == "summary":
        assert result == {
            "projects": 1,
            "applications": 0,
            "trials": 0,
            "quotations": 1,
            "operating": 0,
            "accepting": 0,
        }
    elif path == "overview":
        assert result == {
            "count": 1,
            "items": [
                {
                    "project_type": "ORDINARY",
                    "project_id": project.pk,
                    "application_id": None,
                    "project_code": project.project_code,
                    "project_name": project.project_name,
                    "customer_name": project.customer.customer_name,
                    "pm_name": project.pm.name,
                    "status": "WAITING_QUOTE",
                    "kind": "PROJECT",
                    "row_key": f"PROJECT:{project.pk}",
                }
            ],
        }
    elif path == "notifications":
        assert result == {"count": 0, "unread_count": 0, "items": []}
    elif path == "history":
        assert result["application"]["id"] == project.initiation.pk
    elif path == "people":
        assert result["count"] > 0
        if mode == "GRANULAR":
            progress.delete()
            with pytest.raises(PermissionDenied):
                project_people_options(actor, project.pk)
    else:
        assert result["project_id"] == project.pk


@pytest.mark.parametrize("fixed_read", ["GRANULAR"], indirect=True)
def test_people_options_deny_owner_with_only_self_basics(fixed_read):
    actor, project, _, _ = fixed_read
    with pytest.raises(PermissionDenied):
        project_people_options(actor, project.pk)


@pytest.mark.parametrize("fixed_read", ["GRANULAR"], indirect=True)
def test_fixed_reads_recheck_revocation_and_application_redaction(fixed_read):
    actor, project, quote, grants = fixed_read
    assert output_configuration(actor, project.pk)["can_edit"] is True
    grants["manage_project_output_configuration"].delete()
    assert output_configuration(actor, project.pk)["can_edit"] is False
    assert services.project_history(actor, project.pk)["application"] is not None
    grants["view_application"].delete()
    assert services.project_history(actor, project.pk)["application"] is None
    grants["view_quotation"].delete()
    with pytest.raises(PermissionDenied):
        services.quotation_detail(actor, quote.pk)
    grants["view_project"].delete()
    assert output_configuration(actor, project.pk)["can_edit"] is False
    grants["view_project_output_configuration"].delete()
    for read in (
        lambda: output_configuration(actor, project.pk),
        lambda: services.project_overview(actor),
        lambda: services.project_history(actor, project.pk),
    ):
        with pytest.raises((PermissionDenied, Http404)):
            read()


@pytest.mark.parametrize("fixed_read", ["LEGACY", "GRANULAR"], indirect=True)
@pytest.mark.parametrize(
    "filters", [{"pending_acceptance": True}, {"invoice_status": "UNINVOICED"}]
)
def test_project_filtered_reads_share_admission_authorization(fixed_read, filters):
    actor, _, _, _ = fixed_read
    with CaptureQueriesContext(connection) as queries:
        result = services.projects(actor, **filters)
    print(f"Filtered project {filters}: {len(queries)} SQL")
    assert result == {"count": 0, "items": []}
    assert len(queries) <= 30


def test_delivery_response_uses_fresh_read_authorization(settings):
    from tests.test_granular_project_delivery import payload, setup_action

    ctx = setup_action(settings, "PAUSE", "OPERATING")
    ctx.project.commercial_workflow_version = 2
    ctx.project.save(update_fields=["commercial_workflow_version"])
    grant_operation(ctx.person, "annotation.pause_project_execution", "self")
    grant_operation(ctx.person, "annotation.resume_project_execution", "self")
    with CaptureQueriesContext(connection) as queries:
        result = services.project_delivery_action(
            ctx.actor, ctx.project.pk, payload(ctx, "PAUSE", reason="等待客户确认")
        )
    print(f"Delivery PAUSE: {len(queries)} SQL")
    assert result == {
        "project_id": ctx.project.pk,
        "project_status": "PAUSED",
        "project_version": 2,
        "lifecycle_actions": ["RESUME"],
    }
    assert len(queries) <= 140


@pytest.mark.parametrize("fixed_read", ["LEGACY", "GRANULAR"], indirect=True)
def test_default_project_write_projection_matches_uncached_permission_decisions(fixed_read):
    from modules.annotation.use_cases.access import manages_projects
    from modules.annotation.use_cases.member_permissions import member_permissions_by_project
    from modules.iam.services import (
        active_person_id,
        business_permissions_enabled,
        project_authorization_summary,
        project_direct_eligibility,
        project_has_permission,
        project_permission_scope,
        project_reviewer_eligible,
    )

    actor, project, _, _ = fixed_read

    class FreshScopes:
        def get(self, code, default="none"):
            return project_permission_scope(actor, code)

        def __getitem__(self, code):
            return project_permission_scope(actor, code)

    class UncachedAuthorization:
        """Reference double for ProjectReadAuthorization's read interface.

        Every attribute re-runs a real public decision on access; nothing is kept.
        Denials and routing have no single-purpose service, so each access takes a
        fresh IAM summary.
        """

        has_permission = staticmethod(project_has_permission)

        @property
        def granular(self):
            return business_permissions_enabled()

        @property
        def manager(self):
            return manages_projects(actor)

        @property
        def person_id(self):
            return active_person_id(actor)

        @property
        def scopes(self):
            return FreshScopes()

        @property
        def reviewer_eligible(self):
            return project_reviewer_eligible(actor)

        @property
        def direct_eligibility(self):
            return project_direct_eligibility(actor)

        @property
        def denied_scopes(self):
            return project_authorization_summary(actor, granular=self.granular)["denied_scopes"]

        @property
        def routing_subject(self):
            return project_authorization_summary(actor, granular=self.granular)["routing_subject"]

        def member_permissions(self, user):
            return member_permissions_by_project(user) if self.granular else {}

        def explicitly_denied(self, code, *, owner_person_id):
            person_id = self.person_id
            own = person_id is not None and person_id == owner_person_id
            denied = self.denied_scopes.get(code, ())
            return "all" in denied or ("self" if own else "all_except_self") in denied

    # This reference performs each real public IAM decision independently.
    expected = project_result(actor, project, authorization=UncachedAuthorization())
    assert project_result(actor, project) == expected
