"""Regression tests for HR candidate filtering, recruitment options, and phone normalization."""

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone

from modules.hr import services
from modules.hr.candidate_schemas import CandidatePageQuery
from modules.hr.models import Candidate, CandidateSourceRecord
from modules.hr.use_cases.recruitment_requests import FIXED_OPTIONS
from modules.hr.use_cases.training_checkouts import normalized_phone

pytestmark = pytest.mark.django_db


def test_recruitment_fixed_options_have_no_duplicates():
    for key, values in FIXED_OPTIONS.items():
        assert len(values) == len(set(values)), f"Duplicate option in FIXED_OPTIONS[{key!r}]"


def test_normalized_phone_handles_non_string_values():
    assert normalized_phone(13800138000) == "13800138000"
    assert normalized_phone(None) == ""
    assert normalized_phone("+86 138-0013-8000") == "13800138000"


def _formal_candidate(rec_id: str, details: dict) -> Candidate:
    candidate = Candidate.objects.create(
        source_key=f"feishu-candidate:reg:{rec_id}",
        status="ACTIVE",
        details=details,
    )
    CandidateSourceRecord.objects.create(
        candidate=candidate,
        source="a" * 64,
        record_id=rec_id,
        disposition="internal",
        snapshot=details,
        mapping_version=1,
        last_success_at=timezone.now(),
    )
    return candidate


def test_first_day_pending_filter_includes_project_v1_candidates_without_status(
    django_user_model, settings
):
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_user(username="hr_filter_check")
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=[
                "view_candidate",
                "change_candidate",
                "correct_candidate_training",
                "manage_candidate_training_scope",
            ],
        )
    )

    c_none = _formal_candidate(
        "rec-none", {"name": "新同步无状态", "training_flow": "project_v1"}
    )
    c_empty = _formal_candidate(
        "rec-empty",
        {"name": "新同步空串", "training_flow": "project_v1", "first_day_status": ""},
    )
    c_waiting = _formal_candidate(
        "rec-waiting",
        {"name": "新同步待确定", "training_flow": "project_v1", "first_day_status": "待确定"},
    )
    _formal_candidate(
        "rec-training",
        {"name": "已签退培训中", "training_flow": "project_v1", "first_day_status": "培训中"},
    )
    _formal_candidate(
        "rec-passed",
        {"name": "已通过", "training_flow": "project_v1", "first_day_status": "通过"},
    )

    page = services.candidate_page(actor, query=CandidatePageQuery(first_day="pending"))
    ids = {item["id"] for item in page["items"]}
    assert ids == {c_none.pk, c_empty.pk, c_waiting.pk}


def test_people_page_strips_whitespace_in_search(django_user_model):
    from modules.hr.models import Person

    actor = django_user_model.objects.create_user(username="hr_people_search", is_staff=True)
    actor.user_permissions.add(
        *Permission.objects.filter(content_type__app_label="hr", codename="manage_people")
    )
    person = Person.objects.create(employee_no="MCE000999", name="张去空格")
    result = services.people_page(actor, search="  MCE000999  ")
    assert [item["person_id"] for item in result["items"]] == [person.pk]
    result_by_name = services.people_page(actor, search=" 张去空格 ")
    assert [item["person_id"] for item in result_by_name["items"]] == [person.pk]


def test_candidate_page_query_count_is_constant_across_page_size(django_user_model, settings):
    from datetime import date

    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import Customer, Project, ProjectRequirement
    from modules.hr.models import Person, ProjectTrainingEnrollment, TrainingCheckout
    from modules.organization.models import Organization

    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_user(username="hr_query_budget")
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=[
                "view_candidate",
                "change_candidate",
                "correct_candidate_training",
                "manage_candidate_training_scope",
                "view_pendingonboarding",
                "add_pendingonboarding",
            ],
        )
    )
    company = Organization.objects.create(
        organization_code="PERF-CO",
        organization_name="性能测试公司",
        organization_type="COMPANY",
    )
    pm = Person.objects.create(employee_no="MCE900001", name="测试经理", company=company)
    customer = Customer.objects.create(customer_code="PERF-CUST", customer_name="性能客户")
    requirement = ProjectRequirement.objects.create(name="性能项目需求", customer=customer)
    project = Project.objects.create(
        project_code="PERF-PRJ",
        project_name="性能测试项目",
        customer=customer,
        requirement=requirement,
        pm=pm,
    )
    for idx in range(15):
        candidate = _formal_candidate(
            f"rec-perf-{idx}",
            {
                "name": f"性能候选人{idx}",
                "training_flow": "project_v1",
                "first_day_status": "培训中",
            },
        )
        candidate.training_project = project
        candidate.save(update_fields=["training_project"])
        checkout = TrainingCheckout.objects.create(
            identity_key=f"perf-identity-{idx}",
            identity_app_id="perf-app",
            identity_tenant="perf-tenant",
            identity_open_id=f"ou_perf_{idx}",
            name=f"性能候选人{idx}",
            phone=f"1380000{idx:04d}",
            training_location="重庆",
            intention=TrainingCheckout.Intention.PARTICIPATE,
            candidate=candidate,
            match_state=TrainingCheckout.MatchState.MATCHED,
            business_date=date(2026, 12, 3),
        )
        ProjectTrainingEnrollment.objects.create(
            candidate=candidate,
            checkout=checkout,
            project=project,
            company=company,
            locked_days=3,
            started_on=date(2026, 12, 3),
            deadline_on=date(2026, 12, 5),
        )

    actor_5 = django_user_model.objects.get(pk=actor.pk)
    with CaptureQueriesContext(connection) as q5:
        page5 = services.candidate_page(actor_5, query=CandidatePageQuery(page=1, page_size=5))
    actor_15 = django_user_model.objects.get(pk=actor.pk)
    with CaptureQueriesContext(connection) as q15:
        page15 = services.candidate_page(actor_15, query=CandidatePageQuery(page=1, page_size=15))

    assert len(page5["items"]) == 5
    assert len(page15["items"]) == 15
    assert len(q15) == len(q5), (
        f"Expected constant queries across page_size, got {len(q5)} vs {len(q15)}"
    )
