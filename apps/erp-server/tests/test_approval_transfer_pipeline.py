from dataclasses import replace
from datetime import timedelta

import pytest
from django.utils import timezone

from modules.hr.models import PersonnelChange
from modules.iam.models import IntegrationAuthorityGrant
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.models import ApprovalTargetMapping
from modules.organization.models import Organization, Position
from test_approval_inbox import approval_config, ingest  # noqa: F401
from test_approval_inbox import request as signed_request
from test_approval_lifecycle_pipeline import pipeline, process  # noqa: F401

pytestmark = pytest.mark.django_db


def configure(flow, *, department_authorized=True, target_mapped=True, kind="调岗"):
    company = flow["config"].company
    department = Organization.objects.create(
        organization_code="transfer-target",
        organization_name="目标部门",
        company=company,
        parent=company,
    )
    position = Position.objects.create(
        position_code="transfer-position", position_name="目标职位", company=company
    )
    authority = flow["authority"]
    authority.operation = "POSITION_TRANSFER"
    authority.save()
    if department_authorized:
        IntegrationAuthorityGrant.objects.create(
            principal=authority.principal,
            app_id=authority.app_id,
            tenant_key=authority.tenant_key,
            company=company,
            operation="DEPARTMENT_TRANSFER",
            valid_until=authority.valid_until,
        )
    mapping = MAPPINGS["POSITION_TRANSFER"]
    if target_mapped:
        ApprovalTargetMapping.objects.create(
            config=flow["config"],
            approval_code=mapping.approval_code,
            widget_id=mapping.fields["department"],
            external_value="合成部门选项",
            kind="DEPARTMENT",
            department=department,
            updated_by=flow["user"],
        )
        ApprovalTargetMapping.objects.create(
            config=flow["config"],
            approval_code=mapping.approval_code,
            widget_id=mapping.fields["position"],
            external_value="合成职位选项",
            kind="POSITION",
            position=position,
            updated_by=flow["user"],
        )
    flow["remote"]["detail"] = replace(
        flow["remote"]["detail"],
        approval_code=mapping.approval_code,
        initiator_open_id="ou_delegate",
        controls=(
            {
                "id": mapping.subject_widget_id,
                "type": "contact",
                "value": ["employee-user"],
                "open_ids": ["ou_employee"],
            },
            {"id": mapping.fields["application_type"], "type": "radioV2", "value": kind},
            {"id": mapping.fields["department"], "type": "radioV2", "value": "合成部门选项"},
            {"id": mapping.fields["position"], "type": "radioV2", "value": "合成职位选项"},
            {
                "id": mapping.fields["effective_date"],
                "type": "date",
                "value": f"{timezone.localdate()}T00:00:00+08:00",
            },
        ),
    )
    return mapping, department, position


def test_transfer_uses_explicit_mapping_and_shared_assignment_history(request):
    flow = request.getfixturevalue("pipeline")
    mapping, department, position = configure(flow)
    event = process(ingest(*signed_request(approval_code=mapping.approval_code)))
    assert event.status == "PROCESSED"
    change = PersonnelChange.objects.get(source_event=event)
    assert change.status == "APPLIED"
    flow["person"].refresh_from_db()
    flow["assignment"].refresh_from_db()
    assert flow["person"].organization_id == department.pk
    assert flow["person"].position_id == position.pk
    assert flow["assignment"].status == "CLOSED"
    assert change.assignment.department_name_snapshot == department.organization_name
    assert change.assignment.position_name_snapshot == position.position_name


@pytest.mark.parametrize(
    "options", [{"department_authorized": False}, {"target_mapped": False}, {"kind": "晋升"}]
)
def test_transfer_requires_explicit_target_and_operation_grants(request, options):
    flow = request.getfixturevalue("pipeline")
    mapping, _, _ = configure(flow, **options)
    event = process(ingest(*signed_request(approval_code=mapping.approval_code)))
    assert event.status == "CONFLICT"
    assert not PersonnelChange.objects.exists()
    flow["assignment"].refresh_from_db()
    assert flow["assignment"].status == "ACTIVE"


def test_delayed_due_transfer_checks_confirmed_position_at_effective_business_date(
    request, monkeypatch
):
    from modules.integration import services as integration

    flow = request.getfixturevalue("pipeline")
    mapping, department, position = configure(flow)
    effective_day = timezone.localdate() + timedelta(days=1)
    position.department = department
    position.validity_mode = "DATE_RANGE"
    position.valid_from = position.valid_until = effective_day
    position.save(update_fields=["department", "validity_mode", "valid_from", "valid_until"])
    detail = flow["remote"]["detail"]
    controls = tuple(
        dict(control, value=f"{effective_day}T00:00:00+08:00")
        if control["id"] == mapping.fields["effective_date"]
        else control
        for control in detail.controls
    )
    flow["remote"]["detail"] = replace(detail, controls=controls)
    event = process(ingest(*signed_request(approval_code=mapping.approval_code)))
    assert event.status == "PROCESSED"
    change = PersonnelChange.objects.get(source_event=event)
    assert change.status == "WAITING"
    # 到期后第二天才执行：当前日期已超出岗位有效期，仍按获批生效日核验。
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at + timedelta(days=1))
    integration.process_due_approval_changes()
    change.refresh_from_db()
    assert change.status == "APPLIED"
    assert change.assignment.effective_from == effective_day
