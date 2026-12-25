"""Regression tests for MMOS 2.17.1 QA defects (MJ-E38F02B21DCB)."""

from __future__ import annotations

import re
from datetime import date, timedelta
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from tests.granular_helpers import create_ready_actor, grant_operation
from tests.test_project_trials import _record_result
from tests.test_rev7_trial_review import trial_setup
from tests.test_trial_failure_219 import EXTERNAL, decide

from modules.annotation.models import ProjectMember, ProjectWorkItem
from modules.annotation.project_status import ProjectStatus as PS
from modules.annotation.use_cases import delivery, project_personnel, projects
from modules.annotation.use_cases.project_work_items import record_shared_completion
from modules.approval import services as approval
from modules.approval.models import ApprovalTask
from modules.audit.api import OperationFilters
from modules.audit.models import BusinessOperation
from modules.audit.services import BUSINESS_ACTIONS, BUSINESS_FIELDS
from modules.audit.use_cases import history as audit_history
from modules.audit.use_cases.labels import (
    OBJECT_TYPE_LABELS,
    action_label_zh,
    format_object_label,
)
from modules.hr.models import Person
from modules.iam import services as iam_services
from modules.iam.models import BusinessPermissionCutover
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db
User = get_user_model()


def test_audit_labels_cover_all_registered_objects_and_actions():
    """PRJ-17 / AUTH-05: 100% of registered object types and actions have Chinese labels."""
    ascii_token = re.compile(r"[a-z]{3,}")
    for object_type in BUSINESS_FIELDS:
        label = OBJECT_TYPE_LABELS.get(object_type, "")
        assert label, f"Missing Chinese OBJECT_TYPE_LABELS entry for {object_type}"
        assert not ascii_token.search(label), f"Raw English leaked in {object_type}: {label}"

    for action in BUSINESS_ACTIONS:
        label = action_label_zh(action)
        assert label, f"Missing Chinese action label for {action}"
        assert not ascii_token.search(label), f"Raw English leaked in {action}: {label}"

    assert (
        format_object_label(
            "training_notification",
            7,
            "training_notification #7",
            granted=True,
        )
        == "培训通知 #7"
    )
    assert (
        format_object_label(
            "project_initiation_request",
            533,
            "project_initiation_request #533",
            granted=True,
        )
        == "立项申请 #533"
    )


def test_audit_operations_localizes_legacy_rows_and_filters_routine_noise():
    """PRJ-17 / AUTH-05: read-time localization + exclude_routine_notifications & exclude_drafts."""
    admin = User.objects.create(username="audit-217-admin", is_superuser=True)
    BusinessOperation.objects.create(
        action="project_training.notification",
        action_label_zh="",
        object_type="training_notification",
        object_id=7,
        object_label_snapshot="training_notification #7",
        actor=None,
        actor_name_snapshot="系统",
        on_behalf_of_name_snapshot="系统",
        acting_mode="SYSTEM_AUTOMATION",
        channel="SYSTEM_JOB",
        request_id=uuid4(),
    )
    BusinessOperation.objects.create(
        action="application.draft_saved",
        action_label_zh="",
        object_type="project_initiation_request",
        object_id=533,
        object_label_snapshot="project_initiation_request #533",
        actor=admin,
        actor_name_snapshot="立项人",
        on_behalf_of_name_snapshot="立项人",
        acting_mode="SELF",
        channel="WEB",
        request_id=uuid4(),
    )
    BusinessOperation.objects.create(
        action="application.submitted",
        action_label_zh="",
        object_type="project_initiation_request",
        object_id=533,
        object_label_snapshot="project_initiation_request #533",
        actor=admin,
        actor_name_snapshot="立项人",
        on_behalf_of_name_snapshot="立项人",
        acting_mode="SELF",
        channel="WEB",
        request_id=uuid4(),
    )

    all_rows = audit_history.operation_page(admin, OperationFilters(source="AUDIT").dict())["items"]
    by_code = {row["action_code"]: row for row in all_rows}
    assert by_code["project_training.notification"]["action"] == "发送培训定时通知"
    assert by_code["project_training.notification"]["label"] == "培训通知 #7"
    assert by_code["application.submitted"]["action"] == action_label_zh("application.submitted")
    assert not re.search(r"[a-z]{3,}", by_code["application.submitted"]["action"])
    assert by_code["application.submitted"]["label"] == "立项申请 #533"

    filtered_noise = audit_history.operation_page(
        admin,
        OperationFilters(source="AUDIT", exclude_routine_notifications=True).dict(),
    )["items"]
    assert all(row["action_code"] != "project_training.notification" for row in filtered_noise)
    assert any(row["action_code"] == "application.submitted" for row in filtered_noise)

    filtered_drafts = audit_history.operation_page(
        admin,
        OperationFilters(
            source="AUDIT",
            object_type="project_initiation_request",
            object_id=533,
            exclude_drafts=True,
        ).dict(),
    )["items"]
    assert [row["action_code"] for row in filtered_drafts] == ["application.submitted"]


def test_authorization_events_expose_readable_object_label():
    """AUTH-04: authorization_events populates readable object_label names."""
    admin = User.objects.create(username="auth-label-admin", is_superuser=True)
    dept = Organization.objects.create(organization_code="QA217D", organization_name="质控中心")
    pos = Position.objects.create(
        position_code="QA217P", position_name="质控专员", organization=dept
    )
    person = Person.objects.create(
        employee_no="QA217001", name="王核验", position=pos, status="EMPLOYED"
    )
    role_data = {
        "kind": "role",
        "name": "质控复核角色",
        "description": "测试角色",
        "permission_codes": ["annotation.view_project"],
        "reason": "新建角色",
    }
    role_preview = iam_services.authorization_preview(admin, role_data)
    role_saved = iam_services.authorization_save(
        admin, {**role_data, "preview_token": role_preview["preview_token"]}
    )
    role_id = role_saved["id"]

    binding_data = {
        "kind": "binding",
        "role_id": role_id,
        "target_type": "person",
        "person_id": person.pk,
        "scopes": [{"permission_code": "annotation.view_project", "scope": "self"}],
        "reason": "授权测试",
    }
    binding_preview = iam_services.authorization_preview(admin, binding_data)
    iam_services.authorization_save(
        admin, {**binding_data, "preview_token": binding_preview["preview_token"]}
    )

    events = iam_services.authorization_events(admin)["items"]
    labels = [getattr(ev, "object_label", "") for ev in events]
    assert "角色：质控复核角色" in labels
    assert any("王核验" in lbl and "质控复核角色" in lbl for lbl in labels)


def test_deleted_authorization_events_format_dict_snapshots_and_legacy_text():
    """MJ-577BA73FC9D4 #1: deleted authorization events format dict target/role and dict strings."""
    admin = User.objects.create(username="auth-del-label-admin", is_superuser=True)
    dept = Organization.objects.create(organization_code="QA217D2", organization_name="审核中心")
    pos = Position.objects.create(
        position_code="QA217P2", position_name="高级标注专员", organization=dept
    )
    person = Person.objects.create(
        employee_no="MCE000000000003", name="刘纯洁1", position=pos, status="EMPLOYED"
    )
    role_data = {
        "kind": "role",
        "name": "标注运营角色",
        "description": "测试删除授权展示",
        "permission_codes": ["annotation.view_project"],
        "reason": "新建角色",
    }
    role_preview = iam_services.authorization_preview(admin, role_data)
    role_id = iam_services.authorization_save(
        admin, {**role_data, "preview_token": role_preview["preview_token"]}
    )["id"]

    # 1) Real person binding deletion (stores target/role as dicts in before.configuration)
    binding_data = {
        "kind": "binding",
        "role_id": role_id,
        "target_type": "person",
        "person_id": person.pk,
        "scopes": [{"permission_code": "annotation.view_project", "scope": "self"}],
        "reason": "新增人员授权",
    }
    binding_preview = iam_services.authorization_preview(admin, binding_data)
    binding_id = iam_services.authorization_save(
        admin, {**binding_data, "preview_token": binding_preview["preview_token"]}
    )["id"]
    del_binding_payload = {"kind": "binding", "id": binding_id, "reason": "回收人员授权"}
    del_binding_preview = iam_services.authorization_delete_preview(admin, del_binding_payload)
    iam_services.authorization_delete(
        admin, {**del_binding_payload, "preview_token": del_binding_preview["preview_token"]}
    )

    # 2) Real department binding deletion
    dept_binding_data = {
        "kind": "binding",
        "role_id": role_id,
        "target_type": "department",
        "department_id": dept.pk,
        "scopes": [{"permission_code": "annotation.view_project", "scope": "self"}],
        "reason": "新增部门授权",
    }
    dept_preview = iam_services.authorization_preview(admin, dept_binding_data)
    dept_binding_id = iam_services.authorization_save(
        admin, {**dept_binding_data, "preview_token": dept_preview["preview_token"]}
    )["id"]
    del_dept_payload = {"kind": "binding", "id": dept_binding_id, "reason": "回收部门授权"}
    del_dept_preview = iam_services.authorization_delete_preview(admin, del_dept_payload)
    iam_services.authorization_delete(
        admin, {**del_dept_payload, "preview_token": del_dept_preview["preview_token"]}
    )

    # 3) Real person exception deletion (after.configuration has kind="exception", archived=True)
    exc_data = {
        "kind": "exception",
        "person_id": person.pk,
        "effect": "deny",
        "scopes": [{"permission_code": "annotation.view_project", "scope": "self"}],
        "reason": "新增禁止例外",
    }
    exc_preview = iam_services.authorization_preview(admin, exc_data)
    exc_id = iam_services.authorization_save(
        admin, {**exc_data, "preview_token": exc_preview["preview_token"]}
    )["id"]
    del_exc_payload = {"kind": "exception", "id": exc_id, "reason": "回收禁止例外"}
    del_exc_preview = iam_services.authorization_delete_preview(admin, del_exc_payload)
    iam_services.authorization_delete(
        admin, {**del_exc_payload, "preview_token": del_exc_preview["preview_token"]}
    )

    # 4) Historical rows with raw Python dict string and malformed text (read-only fallback)
    legacy_dict_str = (
        "{'employee_no': 'MCE000000000003', 'person_name': '刘纯洁1', "
        "'department_name': None, 'position_name': None}"
    )
    legacy_op = BusinessOperation.objects.create(
        action="authorization.deleted",
        object_type="authorization",
        object_id=99001,
        actor=admin,
        actor_name_snapshot="管理员",
        before={
            "configuration": {
                "kind": "binding",
                "target_type": "person",
                "target": legacy_dict_str,
                "role": "{'id': 1, 'name': '历史角色'}",
            }
        },
        after={"configuration": {"kind": "binding", "id": 99001, "archived": True}},
        reason="历史字符串字典记录",
        request_id=uuid4(),
    )
    malformed_op = BusinessOperation.objects.create(
        action="authorization.deleted",
        object_type="authorization",
        object_id=99002,
        actor=admin,
        actor_name_snapshot="管理员",
        before={
            "configuration": {
                "kind": "binding",
                "target_type": "person",
                "target": "{unparseable_raw_text",
            }
        },
        after={"configuration": {"kind": "binding", "id": 99002, "archived": True}},
        reason="异常不可解析文本",
        request_id=uuid4(),
    )

    events = iam_services.authorization_events(admin)["items"]
    by_reason = {ev.reason: getattr(ev, "object_label", "") for ev in events}
    assert by_reason["回收人员授权"] == "刘纯洁1（MCE000000000003） → 标注运营角色"
    assert by_reason["回收部门授权"] == "部门：审核中心 → 标注运营角色"
    assert by_reason["回收禁止例外"] == "刘纯洁1（MCE000000000003） · 明确禁止"
    assert by_reason["历史字符串字典记录"] == "刘纯洁1（MCE000000000003） → 历史角色"
    assert by_reason["异常不可解析文本"] == "{unparseable_raw_text"
    for key in ("回收人员授权", "回收部门授权", "回收禁止例外", "历史字符串字典记录"):
        assert "{" not in by_reason[key]
        assert "employee_no" not in by_reason[key]

    archives = iam_services.authorization_archives(admin)["items"]
    archive_by_reason = {ev.reason: getattr(ev, "object_label", "") for ev in archives}
    assert archive_by_reason["回收人员授权"] == "刘纯洁1（MCE000000000003） → 标注运营角色"
    assert archive_by_reason["回收禁止例外"] == "刘纯洁1（MCE000000000003） · 明确禁止"

    # Historical database rows remain untouched (read-time formatting only).
    legacy_op.refresh_from_db()
    malformed_op.refresh_from_db()
    assert legacy_op.before["configuration"]["target"] == legacy_dict_str
    assert malformed_op.before["configuration"]["target"] == "{unparseable_raw_text"


def test_person_identity_link_action_labels_are_localized():
    """MJ-577BA73FC9D4 #2: person_identity_link.* actions map to natural Chinese business labels."""
    assert action_label_zh("person_identity_link.previewed") == "生成身份关联预检"
    assert action_label_zh("person_identity_link.confirmed") == "确认身份关联"
    assert action_label_zh("person_identity_link.applied") == "执行身份关联"
    assert action_label_zh("person_identity_link.failed") == "身份关联失败"


def test_project_personnel_maps_member_enum_to_chinese(settings):
    """PRJ-05: project_role='MEMBER' is returned as '项目成员' rather than raw 'MEMBER'."""
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    _, pm_client, project, _ = trial_setup()
    pm_user = User.objects.get(pk=int(pm_client.session["_auth_user_id"]))
    member_person = Person.objects.create(employee_no="MEM217", name="项目成员乙")
    ProjectMember.objects.create(
        project=project,
        person=member_person,
        member_type="INTERNAL",
        project_role="MEMBER",
        work_type="TEXT",
        status="ACTIVE",
        joined_at=timezone.now() - timedelta(days=1),
        name_snapshot="项目成员乙",
    )
    rows = project_personnel.project_personnel(pm_user, project.pk)
    member_row = next(r for r in rows if r["employee_no"] == "MEM217")
    assert member_row["roles"] == ["项目成员"]
    assert "MEMBER" not in member_row["roles"]


def test_trial_failure_and_delivery_prevent_inverted_end_date(settings):
    """PRJ-07: ending a project with future planned started_on clamps started_on <= ended_on."""
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.TRIAL_FAILURE_FLOW = "FULL"

    pmo, pm, project, trial = trial_setup()
    future_start = timezone.localdate() + timedelta(days=20)
    project.started_on = future_start
    project.ended_on = None
    project.save(update_fields=["started_on", "ended_on"])

    assert _record_result(pm, trial, **EXTERNAL).status_code == 200
    trial.refresh_from_db()
    response = decide(pmo, trial, "APPROVE", str(uuid4()))
    assert response.status_code == 200, response.content

    project.refresh_from_db()
    assert project.ended_on is not None
    assert project.started_on <= project.ended_on

    # Also verify delivery close clamps future started_on and update_project blocks inverted dates
    pmo_user = User.objects.get(pk=int(pmo.session["_auth_user_id"]))
    project.status = PS.OPERATING
    project.started_on = date(2027, 2, 1)
    project.ended_on = None
    project.save(update_fields=["status", "started_on", "ended_on"])
    delivery._transition(pmo_user, project, PS.CLOSED, "测试结束", {})
    project.refresh_from_db()
    assert project.ended_on is not None
    assert project.started_on <= project.ended_on

    project.status = PS.OPERATING
    project.started_on = date(2026, 6, 10)
    project.ended_on = date(2026, 6, 20)
    project.save(update_fields=["status", "started_on", "ended_on"])
    with pytest.raises(Exception) as exc_info:
        projects.update_project(
            pmo_user, project.pk, {"version": project.version, "ended_on": date(2026, 6, 1)}
        )
    assert "结束日期不能早于开始日期" in str(exc_info.value)


def test_trial_failure_task_uses_past_participle_and_system_work_item_initiator(settings):
    """PRJ-01: external failure decision writes past-participle status and system initiator."""
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.TRIAL_FAILURE_FLOW = "FULL"

    pmo, pm, project, trial = trial_setup()
    assert _record_result(pm, trial, **EXTERNAL).status_code == 200
    trial.refresh_from_db()
    assert decide(pmo, trial, "APPROVE", str(uuid4())).status_code == 200
    task = ApprovalTask.objects.get(
        instance__approval_type="TRIAL_FAILURE_CONFIRM", instance__object_id=trial.pk
    )
    assert task.status == "APPROVED"

    # Simulate legacy verb status row ("APPROVE") and ensure result="APPROVED" filter matches it
    ApprovalTask.objects.filter(pk=task.pk).update(status="APPROVE")
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    reader, reader_person = create_ready_actor(settings, suffix="prj01-reader")
    reviewer_user = User.objects.create(username="prj01-reviewer", is_superuser=True)
    grant_operation(reader_person, "annotation.view_project")
    grant_operation(reader_person, "annotation.view_trial")
    grant_operation(reader_person, "annotation.view_quotation")
    grant_operation(reader_person, "annotation.view_project_signing")
    grant_operation(reader_person, "approval.view_project_team_history")
    team_rows = approval.todos(
        reader, tab="TEAM_HANDLED", result="APPROVED", task_type="TRIAL_FAILURE_CONFIRM"
    )["items"]
    assert any(row["id"] == task.pk for row in team_rows)

    # System-generated work item shows "系统自动发起" as initiator_name
    work_item = ProjectWorkItem.objects.create(
        project=project,
        kind="PROJECT_SIGNING",
        title="确认项目签单",
        source_key=f"project-signing:{project.pk}",
        audience="PMO",
        status="DONE",
        completed_at=timezone.now(),
    )
    record_shared_completion(work_item, reviewer_user)
    signing_rows = approval.todos(reader, tab="TEAM_HANDLED", initiator="系统自动")["items"]
    matched = [r for r in signing_rows if r.get("work_item_id") == work_item.pk]
    assert len(matched) == 1
    assert matched[0]["initiator_name"] == "系统自动发起"
