from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests import test_pmo_project_initiation as pmo_tests

from modules.annotation import services
from modules.annotation.models import (
    Customer,
    Project,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectTrial,
    ProjectTrialResultRevision,
)

from . import test_subproject_applications as foundation_tests
from . import test_subproject_reviews as review_tests

subproject_fixture = foundation_tests.subproject_fixture
review_fixture = review_tests.review_fixture
case = pmo_tests.case

pytestmark = pytest.mark.django_db


def test_retired_field_keeps_existing_inheritance_tokens_valid(review_fixture):
    import hashlib
    import json

    from modules.annotation.subproject_queries import inheritance

    parent = review_fixture.parent
    parent.customer_manager = "历史客户经理"
    parent.save(update_fields=["customer_manager"])
    preview = inheritance(parent)
    assert "customer_manager" not in preview["snapshot"]
    historical = {
        "parent_id": parent.pk,
        "parent_version": parent.version,
        "snapshot": {**preview["snapshot"], "customer_manager": "历史客户经理"},
    }
    expected = hashlib.sha256(
        json.dumps(historical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert preview["inheritance_token"] == expected


def edit(f, row, **extra):
    return f.save(
        application_id=row["id"],
        version=row["version"],
        idempotency_key=str(uuid4()),
        **extra,
    )


def test_independent_fields_and_role_clear_survive_repreview(review_fixture):
    f = review_fixture
    row = f.draft(
        project_fields={"terminal": "子项目终端", "pa_ids": [], "qa_lead_ids": [f.pa_person.pk]}
    )
    assert row["snapshot"]["terminal"] == "子项目终端"
    assert row["snapshot"]["pa_ids"] == [] and row["snapshot"]["pa"] == ""
    assert row["snapshot"]["qa_lead"] == f.pa_person.name
    assert row["inheritance_snapshot"]["snapshot"]["pa_ids"] == [f.pa_person.pk]
    f.parent.terminal = "更新的主项目终端"
    f.parent.save(update_fields=["terminal"])
    row = edit(f, row, project_fields={"project_tag": "子项目标记"})
    assert row["snapshot"]["terminal"] == "子项目终端"
    assert row["snapshot"]["pa_ids"] == []
    assert row["snapshot"]["qa_lead_ids"] == [f.pa_person.pk]
    f.parent.refresh_from_db()
    assert list(
        f.parent.role_assignments.filter(role="PA").values_list("person_id", flat=True)
    ) == [f.pa_person.pk]
    assert f.parent.terminal == "更新的主项目终端"


def test_customer_change_requires_quote_confirmation_and_uses_final_prefix(review_fixture):
    f = review_fixture
    customer = Customer.objects.create(
        customer_code="NEW", customer_name="子项目独立客户", project_prefix="NEW"
    )
    row = f.draft(project_fields={"customer_id": customer.pk, "pa_ids": []})
    assert not row["can_submit"]
    with pytest.raises(HttpError, match="报价"):
        f.submit(row)
    row = edit(
        f,
        row,
        quotation={"pricing_method": "计件", "unit_price": "3.000000"},
        quotation_customer_id=customer.pk,
    )
    assert row["snapshot"]["customer_name"] == "子项目独立客户"
    submitted = f.submit(row)
    result = f.approve(submitted)
    project = Project.objects.get(pk=result["project_id"])
    assert project.customer_id == customer.pk
    assert project.project_code.startswith("NEW")
    assert not project.role_assignments.filter(role="PA").exists()
    f.parent.refresh_from_db()
    assert f.parent.customer_id == f.customer.pk


def test_customer_switch_invalidates_previously_confirmed_quote(review_fixture):
    f = review_fixture
    customer = Customer.objects.create(
        customer_code="NEW", customer_name="独立客户", project_prefix="NEW"
    )
    row = f.draft(project_fields={"customer_id": customer.pk}, quotation_customer_id=customer.pk)
    assert row["quotation_customer_id"] == customer.pk
    row = edit(f, row, project_fields={"customer_id": f.customer.pk})
    assert row["quotation_customer_id"] is None
    with pytest.raises(HttpError, match="报价"):
        f.submit(row)


def test_explicit_unconfirmed_quote_is_not_confirmed_when_customer_reverts(review_fixture):
    f = review_fixture
    row = f.draft(project_fields={}, quotation_customer_id=None)
    assert row["quotation_customer_id"] is None
    assert not row["can_submit"]
    with pytest.raises(HttpError, match="报价"):
        f.submit(row)


@pytest.mark.parametrize("change_customer", [False, True])
def test_omitting_confirmation_cannot_reconfirm_modern_quote(review_fixture, change_customer):
    f = review_fixture
    customer = Customer.objects.create(
        customer_code="ALT", customer_name="其他客户", project_prefix="ALT"
    )
    row = f.draft(
        project_fields={"customer_id": customer.pk if change_customer else f.customer.pk},
        quotation_customer_id=customer.pk if change_customer else None,
    )
    row = edit(
        f,
        row,
        project_fields={"customer_id": f.customer.pk},
        quotation={"pricing_method": "计件", "unit_price": "2"},
    )
    assert row["quotation_customer_id"] is None
    assert row["requires_quotation_confirmation"] is True
    with pytest.raises(HttpError, match="报价"):
        f.submit(row)


def test_legacy_draft_keeps_previous_completeness_rules_when_adding_roles(review_fixture):
    f = review_fixture
    row = f.draft()
    saved = ProjectInitiationRequest.objects.get(pk=row["id"])
    saved.snapshot.update(task_type="", start_date=None)
    saved.save(update_fields=["snapshot"])
    row = edit(f, row, project_fields={"qa_lead_ids": [f.pa_person.pk]})
    assert row["requires_business_fields"] is False
    assert f.submit(row)["status"] == "SUBMITTED"


def test_full_parent_tag_and_date_can_be_saved_without_truncation(review_fixture):
    f = review_fixture
    row = f.draft(project_fields={"project_tag": "标" * 1000, "start_date": "2026-10-20"})
    assert row["snapshot"]["project_tag"] == "标" * 1000
    assert row["snapshot"]["start_date"] == "2026-10-20"


def test_quote_defaults_require_existing_parent_and_quote_visibility(case):
    f = case
    trial = ProjectTrial.objects.create(project=f.parent)
    revision = ProjectTrialResultRevision.objects.create(
        trial=trial, revision=1, result="SUCCESS", recorded_by=f.pm.user, recorded_at=timezone.now()
    )
    ProjectQuote.objects.create(
        project=f.parent,
        round=1,
        trial_result_revision=revision,
        is_legacy=False,
        status="SUCCEEDED",
        pricing_method="计件",
        unit_price="8.500000",
        created_by=f.pm.user,
        submitted_by=f.pm.user,
        submitted_at=timezone.now(),
    )
    with pytest.raises(PermissionDenied):
        services.subproject_inheritance(f.pm.user, f.parent.pk)
    pmo_tests.grant(f.pmo.user, f.pmo.person, "view_quotation")
    allowed = services.subproject_inheritance(f.pmo.user, f.parent.pk)
    assert allowed["quotation"] == {
        "pricing_method": "计件",
        "unit_price": "8.500000",
        "currency": "CNY",
    }


def test_pmo_default_pm_is_prefilled_only_while_qualified(case):
    f = case
    result = services.subproject_inheritance(f.pmo.user, f.parent.pk)
    assert result["default_pm_id"] == f.other.person.pk
    f.other.person.employment_status = "LEFT"
    f.other.person.save(update_fields=["employment_status"])
    result = services.subproject_inheritance(f.pmo.user, f.parent.pk)
    assert result["default_pm_id"] is None


@pytest.mark.parametrize(
    "fields", [{"pm_id": 1}, {"parent_id": 1}, {"customer_name": "伪造"}, {"project_code": "X"}]
)
def test_extra_fields_cannot_override_identity_or_system_values(review_fixture, fields):
    with pytest.raises(HttpError) as error:
        review_fixture.draft(project_fields=fields)
    assert error.value.status_code == 422
    assert not ProjectInitiationRequest.objects.exists()


def test_rejects_ineligible_selected_role_and_inactive_customer(review_fixture):
    f = review_fixture
    with pytest.raises(HttpError) as error:
        f.draft(project_fields={"qa_lead_ids": [f.person.pk]})
    assert error.value.status_code == 422
    customer = Customer.objects.create(
        customer_code="OFF", customer_name="停用客户", project_prefix="OFF", status="INACTIVE"
    )
    with pytest.raises(HttpError, match="客户已停用") as error:
        f.draft(project_fields={"customer_id": customer.pk})
    assert error.value.status_code == 409
    assert not ProjectInitiationRequest.objects.exists()


def test_new_child_cannot_copy_departed_parent_but_saved_child_can_keep_and_remove_pa(
    review_fixture,
):
    f = review_fixture
    row = f.draft()
    f.pa_person.employment_status = "LEFT"
    f.pa_person.save()
    kept = edit(f, row, project_fields={"project_tag": "keep historic PA"})
    assert kept["snapshot"]["pa_ids"] == [f.pa_person.pk]
    with pytest.raises(HttpError) as error:
        edit(f, kept, project_fields={"qa_lead_ids": [f.pa_person.pk]})
    assert error.value.status_code == 422
    cleared = edit(f, kept, project_fields={"pa_ids": []})
    assert cleared["snapshot"]["pa_ids"] == []
    with pytest.raises(HttpError) as error:
        edit(f, cleared, project_fields={"pa_ids": [f.pa_person.pk]})
    assert error.value.status_code == 422
    with pytest.raises(HttpError) as error:
        f.draft(idempotency_key=str(uuid4()))
    assert error.value.status_code == 422


def test_role_options_require_creation_and_only_return_eligible_projection(review_fixture):
    f = review_fixture
    rows = services.subproject_field_options(f.creator, "people", search=f.pa_person.employee_no)
    assert rows["items"] == [
        {"id": f.pa_person.pk, "label": f"{f.pa_person.name} · {f.pa_person.employee_no}"}
    ]
    assert (
        services.subproject_field_options(f.creator, "people", search=f.person.employee_no)["items"]
        == []
    )
    with pytest.raises(PermissionDenied):
        services.subproject_field_options(f.pa, "people")
