from uuid import uuid4

import pytest
from tests.test_pmo_project_initiation import case as case
from tests.test_pmo_project_initiation import grant, ok, post

from modules.annotation import services
from modules.annotation.models import (
    Project,
    ProjectGroupApprovalEvent,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectRequirement,
    ProjectTrial,
    SubprojectApprovalEvent,
)
from modules.approval.models import ApprovalAction, ApprovalTask

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def revision(settings):
    settings.PROJECT_FLOW_REVISION = 7
    settings.PROJECT_UNIFIED_INITIATION_ENABLED = True


def create(f, **changes):
    return {
        "idempotency_key": str(uuid4()),
        "initiation_entry": "PM",
        "project_name": "新项目",
        "action": "SUBMIT",
        "requirement_input": {
            "name": "本单来源",
            "business_type": "标注",
            "customer_id": f.requirement.customer_id,
        },
        "customer_id": f.requirement.customer_id,
        "task_type": "测评",
        "start_date": "2026-10-23",
        "plan_end_date": "2026-11-21",
        "pricing_method": "计件",
        "security_level": "L2",
        "requires_trial": False,
        "quotation_timing": "DEFERRED_BEFORE_ACCEPTANCE",
        **changes,
    }


def send(f, data):
    return post(
        f.pmo.client if data.get("initiation_entry") == "PMO" else f.pm.client,
        "applications/unified",
        data,
    )


def review(f, row, **data):
    return post(
        f.pmo.client,
        f"applications/{row['id']}/review",
        {"version": row["version"], "decision": "APPROVE", **data},
    )


def test_submission_review_and_reassignment(case):
    f = case
    data = create(f)
    row = ok(send(f, data))
    assert ok(send(f, data))["id"] == row["id"]
    assert send(f, {**data, "project_name": "其他项目"}).status_code == 409
    assert ProjectRequirement.objects.get(name="本单来源").status == "CLAIMING"
    assert ApprovalTask.objects.count() == 1
    for bad in (
        {"requires_trial": True},
        {"quotation_timing": None},
        {"preset": "QUICK"},
        {"snapshot": {"requires_trial": None}},
    ):
        assert (
            review(
                f, row, business_changes={**bad, "project_name": "禁止生效"}, edit_reason="测试"
            ).status_code
            == 422
        )
    assert not ApprovalAction.objects.exists()
    result = ok(
        review(
            f,
            row,
            business_changes={"project_name": "最终项目", "pm_id": f.other.person.pk},
            edit_reason="改派",
        )
    )
    project = Project.objects.get(pk=result["project_id"])
    assert (project.pm_id, project.project_name, project.status) == (
        f.other.person.pk,
        "最终项目",
        "WAITING_START",
    )
    assert not ProjectTrial.objects.filter(project=project).exists()
    assert result["submission_history"][0]["snapshot"]["project_name"] == "新项目"
    assert result["review"]["business_changes"]["project_name"]["effective"] is True
    assert ProjectGroupApprovalEvent.objects.filter(project=project).count() == 1
    assert review(f, row).status_code == 409


def test_return_reuses_application_and_source(case):
    f = case
    row = ok(send(f, create(f)))
    returned = ok(
        review(
            f,
            row,
            decision="RETURN",
            reason="请修改",
            edit_reason="建议名称",
            business_changes={"project_name": "退回的建议稿"},
        )
    )
    assert returned["snapshot"]["project_name"] == "新项目"
    assert returned["review"]["review_snapshot"]["project_name"] == "退回的建议稿"
    assert not ProjectGroupApprovalEvent.objects.exists()
    second = ok(
        send(
            f,
            {
                "application_id": row["id"],
                "version": returned["version"],
                "action": "SUBMIT",
                "idempotency_key": str(uuid4()),
                "requires_trial": True,
                "quotation_timing": "BEFORE_START",
            },
        )
    )
    assert row["id"] == second["id"]
    assert row["requirement_id"] == second["requirement_id"]
    assert len(second["submission_history"]) == 2
    approved = ok(review(f, second))
    assert ProjectTrial.objects.get(project_id=approved["project_id"]).status == "IN_PROGRESS"


@pytest.mark.parametrize("child", [True, False])
def test_direct_no_fake_approval(case, child):
    f = case
    data = create(
        f,
        initiation_entry="PMO",
        action="DIRECT",
        requires_trial=True,
        pm_id=f.pm.person.pk,
        requirement_input=None,
    )
    if child:
        data.update(
            parent_id=f.parent.pk, parent_version=f.parent.version, project_type="SUBPROJECT"
        )
    result = ok(send(f, data))
    assert ok(send(f, data))["project_id"] == result["project_id"]
    assert ProjectTrial.objects.filter(project_id=result["project_id"]).exists()
    assert not ApprovalTask.objects.exists() and not ApprovalAction.objects.exists()
    model = SubprojectApprovalEvent if child else ProjectGroupApprovalEvent
    assert model.objects.filter(project_id=result["project_id"]).count() == 1
    proof = services.project_group_approval_proof(result["project_type"], result["id"], 0)
    assert proof["initiation_method"] == "DIRECT"


def test_direct_cancel_and_quote(case):
    f = case
    grant(f.pmo.user, f.pmo.person, "perform_project_quotation")
    draft = ok(
        send(
            f,
            create(
                f,
                action="SAVE",
                initiation_entry="PMO",
                pm_id=f.pm.person.pk,
                requirement_input=None,
                auto_create_feishu_group=False,
            ),
        )
    )
    result = ok(
        send(
            f,
            {
                "idempotency_key": str(uuid4()),
                "application_id": draft["id"],
                "version": draft["version"],
                "action": "DIRECT",
                "initiation_entry": "PMO",
                "quotation": {"pricing_method": "计件", "unit_price": "1.2"},
            },
        )
    )
    assert result["group_decision"] == "已取消自动建群"
    assert ProjectQuote.objects.get(project_id=result["project_id"]).status == "SUCCEEDED"
    assert not ProjectGroupApprovalEvent.objects.exists()


def test_reference_does_not_claim_and_rechecks_source(case):
    f = case
    data = create(
        f,
        requirement_input=None,
        source_requirement_id=f.requirement.pk,
        source_requirement_version=f.requirement.version,
    )
    assert send(f, data).status_code == 403
    f.requirement.status = "CLAIMED"
    f.requirement.save()
    ProjectInitiationRequest.objects.create(
        actor=f.pm.user, responsible_pm=f.pm.person, status="APPROVED", requirement=f.requirement
    )
    row = ok(send(f, data))
    source = ProjectRequirement.objects.get(pk=f.requirement.pk)
    assert source.status == "CLAIMED"
    source.version += 1
    source.save()
    assert review(f, row).status_code == 409
    assert not ApprovalAction.objects.exists()


def test_reference_draft_can_switch_to_inline_after_access_is_lost(case):
    f = case
    f.requirement.status = "CLAIMED"
    f.requirement.save()
    previous = ProjectInitiationRequest.objects.create(
        actor=f.pm.user, responsible_pm=f.pm.person, status="APPROVED", requirement=f.requirement
    )
    data = create(
        f,
        action="SAVE",
        requirement_input=None,
        source_requirement_id=f.requirement.pk,
        source_requirement_version=f.requirement.version,
    )
    draft = ok(send(f, data))
    previous.responsible_pm = f.other.person
    previous.save()
    update = {"application_id": draft["id"], "version": draft["version"]}
    assert send(f, {**data, **update, "idempotency_key": str(uuid4())}).status_code == 403
    submitted = ok(send(f, create(f, **update, source_requirement_id=None)))
    assert submitted["status"] == "SUBMITTED"
    assert submitted["source_requirement_id"] is None
    assert submitted["requirement_id"] != f.requirement.pk
    f.requirement.refresh_from_db()
    assert f.requirement.status == "CLAIMED"


@pytest.mark.parametrize("entry", ["PM", "PMO"])
def test_partial_draft_can_be_completed_and_submitted_in_one_write(case, entry):
    f = case
    direct = entry == "PMO"
    data = create(f, initiation_entry=entry, pm_id=f.pm.person.pk)
    if direct:
        data.update(action="DIRECT", requirement_input=None)
    draft = ok(send(f, {**data, "action": "SAVE", "project_name": ""}))
    assert draft["can_edit"]
    assert draft["can_direct_initiate"] is direct
    assert draft["can_submit"] is not direct
    data.update(application_id=draft["id"], version=draft["version"], idempotency_key=str(uuid4()))
    assert send(f, {**data, "project_name": ""}).status_code == 422
    result = ok(send(f, data))
    assert result["status"] == ("APPROVED" if direct else "SUBMITTED")


@pytest.mark.parametrize("case", ["GRANULAR"], indirect=True)
def test_edit_permission_alone_cannot_submit_partial_draft(case):
    from modules.iam.models import PermissionScope

    f = case
    PermissionScope.objects.filter(
        person=f.pm.person, permission__codename="submit_application"
    ).delete()
    draft = ok(send(f, create(f, action="SAVE", project_name="")))
    assert draft["can_edit"] and not draft["can_submit"]
    data = create(f, application_id=draft["id"], version=draft["version"])
    assert send(f, data).status_code == 403
    assert not ApprovalTask.objects.exists()


def test_missing_source_draft_and_atomic_refusal(case):
    f = case
    data = create(f, requirement_input={"source_text": "只有原文"})
    assert send(f, data).status_code == 422
    assert not ProjectInitiationRequest.objects.exists()
    row = ok(send(f, {**data, "action": "SAVE"}))
    assert row["status"] == "EDITING"
    assert not ApprovalTask.objects.exists()


def test_cli_effective_approval_and_protected_choices(case):
    from django.db import transaction
    from ninja.errors import HttpError

    from modules.approval import services as approval

    f = case
    params = create(f)
    params.pop("idempotency_key")
    command = "application.unified"
    preview = services.cli_sensitive_preview(f.pm.user, command, params)
    assert not ProjectInitiationRequest.objects.exists()
    assert preview.impact["requires_trial"] is False
    with transaction.atomic():
        services.cli_sensitive_preview(f.pm.user, command, params, lock=True)
        _, row = services.cli_sensitive_execute(
            f.pm.user, command, params, key="cli-01", prepared=None
        )
    decision = "approval.application.approve"
    changes = dict(
        task_id=row["todo_id"],
        version=row["version"],
        reason="",
        edit_reason="修正",
        business_changes={"project_name": "审核后项目"},
    )
    with pytest.raises(HttpError) as exc:
        approval.cli_sensitive_preview(
            f.pmo.user, decision, {**changes, "business_changes": {"requires_trial": None}}
        )
    assert exc.value.status_code == 422
    with transaction.atomic():
        preview = approval.cli_sensitive_preview(f.pmo.user, decision, changes, lock=True)
        assert preview.impact["quotation_timing"] == "DEFERRED_BEFORE_ACCEPTANCE"
        approval.cli_sensitive_execute(f.pmo.user, decision, changes, key="cli-02", prepared=None)
    assert Project.objects.filter(project_name="审核后项目", status="WAITING_START").exists()


def test_inline_attachment_and_round_supplement(case):
    from tests.test_pmo_project_initiation import BASE
    from tests.test_requirement_attachments import image

    from modules.integration.models import FileObject

    f = case
    url = BASE + "requirement-attachments"
    first = ok(f.pm.client.post(url + "?initiation=true", {"file": image()}))["file_id"]
    body = create(f)
    body["requirement_input"]["attachment_file_ids"] = [first, first + 50]
    assert send(f, body).status_code == 422
    assert FileObject.objects.get(pk=first).owner_kind == "REQUIREMENT_STAGING"
    body["requirement_input"]["attachment_file_ids"] = [first]
    row = ok(send(f, body))
    returned = ok(review(f, row, decision="RETURN", reason="补充文件"))
    app_id = row["id"]
    second = ok(f.pm.client.post(url + f"?application_id={app_id}", {"file": image("second.png")}))[
        "file_id"
    ]
    next_row = ok(
        send(
            f,
            {
                "application_id": app_id,
                "version": returned["version"],
                "action": "SUBMIT",
                "idempotency_key": str(uuid4()),
                "append_attachment_file_ids": [second],
            },
        )
    )
    assert next_row["requirement_id"] == row["requirement_id"]
    path = BASE + f"requirements/{row['requirement_id']}/attachments?application_id={app_id}"
    assert [file["attachment_role"] for file in ok(f.pmo.client.get(path))] == [
        "ORIGINAL",
        "SUPPLEMENT",
    ]
    assert f.other.client.get(path).status_code == 403


def test_claim_form_and_withdraw_resubmission(case):
    from tests.test_requirement_flow_revision7 import claim

    f = case
    original = claim(f)
    submitted = ok(
        send(
            f,
            {
                "application_id": original["id"],
                "version": original["version"],
                "idempotency_key": str(uuid4()),
                "action": "SUBMIT",
                "requires_trial": False,
                "quotation_timing": "BEFORE_START",
            },
        )
    )
    assert submitted["initiation_source"] == "REQUIREMENT_CLAIM"
    withdrawn = ok(
        post(
            f.pm.client,
            f"applications/{submitted['id']}/withdraw",
            {"version": submitted["version"], "reason": "重新核对"},
        )
    )
    assert withdrawn["can_edit"]
    next_row = ok(
        send(
            f,
            {
                "application_id": original["id"],
                "version": withdrawn["version"],
                "idempotency_key": str(uuid4()),
                "action": "SUBMIT",
                "requires_trial": True,
            },
        )
    )
    result = ok(review(f, next_row))
    assert len(result["submission_history"]) == 2
    assert result["project_status"] == "TRIAL"


def test_pm_child_and_grandchild_guards(case):
    f = case
    f.parent.pm = f.pm.person
    f.parent.save()
    data = create(
        f,
        project_type="SUBPROJECT",
        parent_id=f.parent.pk,
        parent_version=f.parent.version,
        entry_source="PROJECT_DETAIL",
        entry_parent_id=f.parent.pk,
        requires_trial=True,
    )
    submitted = ok(send(f, data))
    bad = review(
        f,
        submitted,
        business_changes={"parent_id": None, "project_type": "ORDINARY"},
        edit_reason="改为主项",
    )
    assert bad.status_code == 422
    result = ok(review(f, submitted))
    project = Project.objects.get(pk=result["project_id"])
    assert project.parent_id == f.parent.pk and project.status == "TRIAL"
    assert project.requirement_id == result["requirement_id"]
    assert (
        send(
            f,
            {
                **data,
                "idempotency_key": str(uuid4()),
                "parent_id": project.pk,
                "entry_parent_id": project.pk,
                "parent_version": project.version,
            },
        ).status_code
        == 422
    )


@pytest.mark.parametrize("child", [False, True])
def test_direct_creation_matrix_and_cutover(case, child):
    from tests.test_pmo_project_initiation import BASE

    from modules.annotation.models.project_flow import ProjectWorkItem

    f = case
    capabilities = ok(f.pmo.client.get(BASE + "capabilities"))
    assert capabilities["unified_initiation_enabled"] and capabilities["can_pmo_ordinary_initiate"]
    if child:
        preview = services.subproject_inheritance(
            f.pm.user if f.parent.pm_id == f.pm.person.pk else f.pmo.user, f.parent.pk
        )
        legacy = {
            "idempotency_key": "old-client",
            "project_name": "旧入口不能绕过流程",
            "parent_id": f.parent.pk,
            "parent_version": f.parent.version,
            "inheritance_token": preview["inheritance_token"],
        }
        assert post(f.pmo.client, "subprojects/applications", legacy).status_code == 409
    for requires_trial in (True, False):
        for timing in ("BEFORE_START", "DEFERRED_BEFORE_ACCEPTANCE"):
            data = create(
                f,
                project_name=f"矩阵-{requires_trial}-{timing}",
                initiation_entry="PMO",
                action="SAVE",
                pm_id=f.pm.person.pk,
                requirement_input=None,
                requires_trial=requires_trial,
                quotation_timing=timing,
                project_type="SUBPROJECT" if child else "ORDINARY",
                parent_id=f.parent.pk if child else None,
            )
            draft = ok(send(f, data))
            assert draft["project_id"] is None
            result = ok(
                send(
                    f,
                    {
                        "application_id": draft["id"],
                        "version": draft["version"],
                        "action": "DIRECT",
                        "initiation_entry": "PMO",
                        "idempotency_key": str(uuid4()),
                    },
                )
            )
            project = Project.objects.get(pk=result["project_id"])
            assert project.requires_trial is requires_trial and project.quotation_timing == timing
            assert ProjectTrial.objects.filter(project=project).exists() is requires_trial
            pending = ProjectWorkItem.objects.filter(
                project=project, kind="PROJECT_QUOTATION", status="OPEN"
            )
            if requires_trial:
                assert project.status == "TRIAL" and not pending.exists()
            else:
                assert project.status == (
                    "WAITING_QUOTE" if timing == "BEFORE_START" else "WAITING_START"
                )
                assert pending.get().is_deferred is (timing != "BEFORE_START")
    assert not ApprovalTask.objects.exists()


def test_pmo_claim_and_atomic_direct_creation(case):
    f = case
    row = ok(post(f.pmo.client, "applications/pmo", f.payload))
    assert row["initiation_source"] == "REQUIREMENT_CLAIM" and row["can_direct_initiate"]
    assert row["requirement_input"]["name"] == f.requirement.name
    result = ok(
        send(
            f,
            {
                "initiation_entry": "PMO",
                "application_id": row["id"],
                "version": row["version"],
                "action": "DIRECT",
                "idempotency_key": str(uuid4()),
                "auto_create_feishu_group": False,
            },
        )
    )
    assert result["project_status"] == "TRIAL"
    assert result["group_decision"] == "已取消自动建群"
    assert not ApprovalAction.objects.exists() and not ApprovalTask.objects.exists()


def test_source_authority_and_draft_version_are_rechecked(case):
    f = case
    row = ok(send(f, create(f, action="SAVE")))
    submit = {
        "action": "SUBMIT",
        "application_id": row["id"],
        "version": row["version"],
        "idempotency_key": str(uuid4()),
    }
    assert post(f.other.client, "applications/unified", submit).status_code == 403
    assert send(f, {**submit, "version": row["version"] + 1}).status_code == 409
    assert not ApprovalTask.objects.exists()
    assert not ProjectRequirement.objects.filter(name="本单来源").exists()
    submitted = ok(send(f, submit))
    assert (
        post(
            f.pm.client,
            f"applications/{submitted['id']}/review",
            {
                "version": submitted["version"],
                "decision": "APPROVE",
            },
        ).status_code
        == 403
    )
    assert not ApprovalAction.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_changed_review_racing_withdrawal_commits_once(case):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections
    from ninja.errors import HttpError

    from modules.iam.models import User

    f = case
    row = ok(send(f, create(f)))
    barrier = Barrier(2)

    def decide(actor_id, approve):
        close_old_connections()
        try:
            actor = User.objects.get(pk=actor_id)
            barrier.wait(timeout=15)
            if approve:
                return services.review_application(
                    actor,
                    row["id"],
                    {
                        "version": row["version"],
                        "decision": "APPROVE",
                        "business_changes": {"project_name": "竞争后生效稿"},
                        "edit_reason": "更新名称",
                    },
                )["status"]
            return services.withdraw_application(
                actor,
                row["id"],
                {
                    "version": row["version"],
                    "reason": "撤回补充",
                },
            )["status"]
        except HttpError as exc:
            return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(decide, f.pmo.user.pk, True),
            executor.submit(decide, f.pm.user.pk, False),
        ]
        outcomes = [future.result(timeout=35) for future in futures]
    assert outcomes.count(409) == 1
    actual = ProjectInitiationRequest.objects.get(pk=row["id"])
    assert actual.status in ("APPROVED", "WITHDRAWN")
    assert actual.status in outcomes
    expected = int(actual.status == "APPROVED")
    assert Project.objects.filter(project_name="竞争后生效稿").count() == expected
    assert ApprovalAction.objects.count() == expected
    assert ProjectGroupApprovalEvent.objects.count() == expected


def test_assigned_reviewer_can_select_pm_but_not_direct_initiate(case):
    from tests.test_pmo_project_initiation import BASE

    from modules.iam.models import PermissionScope

    f = case
    row = ok(send(f, create(f)))
    f.pmo.user.user_permissions.remove(
        *f.pmo.user.user_permissions.filter(codename="direct_create_project")
    )
    PermissionScope.objects.filter(
        person=f.pmo.person, permission__codename="direct_create_project"
    ).delete()
    url = BASE + "applications/pmo/pm-options"
    assert f.pmo.client.get(url).status_code == 403
    assert f.pm.client.get(url, {"application_id": row["id"]}).status_code == 403
    assert ok(f.pmo.client.get(url, {"application_id": row["id"]}))["count"] >= 1
    ok(review(f, row))
    assert f.pmo.client.get(url, {"application_id": row["id"]}).status_code == 403


def test_effective_quote_changes_are_permission_filtered(case):
    from tests.test_pmo_project_initiation import BASE

    f = case
    grant(f.pmo.user, f.pmo.person, "perform_project_quotation")
    row = ok(send(f, create(f)))
    price = {"pricing_method": "计件", "unit_price": "2.17", "currency": "CNY"}
    approved = ok(review(f, row, business_changes={"quotation": price}, edit_reason="随单定价"))
    assert approved["submission_history"][0]["quotation_change"]["after"] == price
    assert ProjectQuote.objects.filter(
        project_id=approved["project_id"], status="SUCCEEDED"
    ).exists()
    visible = ok(f.pm.client.get(BASE + f"applications/{row['id']}"))
    assert (
        visible["quotation"] is None
        and visible["submission_history"][0]["quotation_change"] is None
    )
    assert "quotation" not in visible["review"]["business_changes"]


def test_review_supplements_are_scoped_to_round_and_cannot_be_rebound(case):
    from tests.test_pmo_project_initiation import BASE
    from tests.test_requirement_attachments import image

    f = case
    row = ok(send(f, create(f)))
    app = row["id"]
    requirement = row["requirement_id"]
    upload = BASE + f"requirement-attachments?application_id={app}"
    path = BASE + f"requirements/{requirement}/attachments"
    read = path + f"?application_id={app}"

    assert f.other.client.post(upload, {"file": image()}).status_code == 403
    assert f.pm.client.post(upload, {"file": image()}).status_code == 403
    first = ok(f.pmo.client.post(upload, {"file": image()}))["file_id"]
    edits = {"append_attachment_file_ids": [first]}
    returned = ok(
        review(
            f, row, decision="RETURN", reason="补证", business_changes=edits, edit_reason="附核对件"
        )
    )
    assert (
        returned["review"]["business_changes"]["append_attachment_file_ids"]["effective"] is False
    )
    assert f.pmo.client.post(upload, {"file": image()}).status_code == 403
    assert ok(f.pmo.client.get(path)) == []
    assert [x["file_id"] for x in ok(f.pm.client.get(read))] == [first]
    assert f.other.client.get(read).status_code == 403
    assert f.other.client.get(path + f"/{first}?application_id={app}").status_code == 403

    second = ok(f.pm.client.post(upload, {"file": image("reply.png")}))["file_id"]
    next_round = ok(
        send(
            f,
            {
                "application_id": app,
                "version": returned["version"],
                "action": "SUBMIT",
                "idempotency_key": str(uuid4()),
                "append_attachment_file_ids": [second],
            },
        )
    )
    assert review(f, next_round, business_changes=edits, edit_reason="重复挂接").status_code == 422
    assert ApprovalTask.objects.get(pk=next_round["todo_id"]).status == "PENDING"
    third = ok(f.pmo.client.post(upload, {"file": image("last.png")}))["file_id"]
    approved = ok(
        review(
            f,
            next_round,
            business_changes={"append_attachment_file_ids": [third]},
            edit_reason="终稿",
        )
    )
    assert approved["review"]["business_changes"]["append_attachment_file_ids"]["effective"] is True
    assert [x["file_id"] for x in ok(f.pm.client.get(read))] == [first, second, third]
    assert ok(f.pmo.client.get(path)) == []


def test_direct_application_attachment_without_requirement(case):
    from tests.test_pmo_project_initiation import BASE
    from tests.test_requirement_attachments import image

    f = case
    upload = BASE + "requirement-attachments?initiation=true"
    file_id = ok(f.pmo.client.post(upload, {"file": image()}))["file_id"]
    draft = ok(
        send(
            f,
            create(
                f,
                action="SAVE",
                initiation_entry="PMO",
                pm_id=f.pm.person.pk,
                requirement_input=None,
                append_attachment_file_ids=[file_id],
            ),
        )
    )
    assert draft["pending_attachment_file_ids"] == [file_id]
    saved = ok(
        send(
            f,
            {
                "action": "DIRECT",
                "application_id": draft["id"],
                "version": draft["version"],
                "initiation_entry": "PMO",
                "idempotency_key": str(uuid4()),
            },
        )
    )
    assert saved["requirement_id"] is None
    assert not saved["pending_attachment_file_ids"]
    path = BASE + f"applications/{saved['id']}/attachments"
    assert [item["file_id"] for item in ok(f.pmo.client.get(path))] == [file_id]
    download = f.pmo.client.get(f"{path}/{file_id}?preview=true")
    assert download.status_code == 200
    assert b"".join(download.streaming_content).startswith(b"\x89PNG")
    assert f.other.client.get(f"{path}/{file_id}").status_code == 403
    assert f.pmo.client.get(path + "?submission_round=1").status_code == 404
    assert not ApprovalTask.objects.exists()


def test_application_materials_follow_reference_change_but_originals_are_frozen(case):
    from tests.test_pmo_project_initiation import BASE
    from tests.test_requirement_attachments import image

    f = case
    upload = BASE + "requirement-attachments?initiation=true"
    sources = []
    originals = []
    for i in range(2):
        first = ok(f.pm.client.post(upload, {"file": image()}))["file_id"]
        body = create(f, project_name=f"第{i}轮项目")
        body["requirement_input"].update(name=f"第{i}轮原件", attachment_file_ids=[first])
        approved = ok(review(f, ok(send(f, body))))
        sources.append(ProjectRequirement.objects.get(pk=approved["requirement_id"]))
        originals.append(first)

    supplement = ok(f.pm.client.post(upload, {"file": image()}))["file_id"]
    data = create(
        f,
        requirement_input=None,
        source_requirement_id=sources[0].pk,
        source_requirement_version=sources[0].version,
        append_attachment_file_ids=[supplement],
    )
    pending = ok(send(f, data))
    app = pending["id"]
    url = BASE + f"applications/{app}/attachments"
    assert [item["file_id"] for item in ok(f.pm.client.get(url))] == [originals[0], supplement]
    changed = ok(
        review(
            f,
            pending,
            business_changes={
                "source_requirement_id": sources[1].pk,
                "source_requirement_version": sources[1].version,
            },
            edit_reason="变更引用来源",
        )
    )
    assert changed["source_requirement_id"] == sources[1].pk
    from modules.annotation.cli import cli_read
    from modules.annotation.cli_schemas import CliInitiationApplicationOut
    from modules.integration.cli import cli_download_command

    for round_no, original in [(1, originals[0]), (None, originals[1])]:
        params = {"id": app, "submission_round": round_no}
        projected = CliInitiationApplicationOut.model_validate(
            cli_read(f.pm.user, "application.get", params)
        )
        assert projected.attachment_round == round_no
        assert [item.file_id for item in projected.attachments] == [original, supplement]
        stream = cli_download_command(
            f.pm.user,
            "file.download",
            {"id": original, "application_id": app, "submission_round": round_no},
        )
        assert b"".join(stream.streaming_content).startswith(b"\x89PNG")
    assert [item["file_id"] for item in ok(f.pm.client.get(url))] == [originals[1], supplement]
    assert [item["file_id"] for item in ok(f.pm.client.get(url + "?submission_round=1"))] == [
        originals[0],
        supplement,
    ]
    assert f.pm.client.get(url + f"/{originals[0]}").status_code == 403
    assert f.pm.client.get(url + f"/{originals[1]}?submission_round=1").status_code == 403
    assert f.other.client.get(url + "?submission_round=1").status_code == 403
    response = f.pm.client.get(url + f"/{supplement}")
    assert response.status_code == 200
    assert b"".join(response.streaming_content).startswith(b"\x89PNG")
    for source, original in zip(sources, originals, strict=True):
        assert [
            item["file_id"]
            for item in ok(f.pmo.client.get(BASE + f"requirements/{source.pk}/attachments"))
        ] == [original]


def test_lost_historical_read_revokes_reference_snapshot_and_originals(case):
    from tests.test_pmo_project_initiation import BASE
    from tests.test_requirement_attachments import image

    f = case
    original = ok(
        f.pm.client.post(BASE + "requirement-attachments?initiation=true", {"file": image()})
    )["file_id"]
    data = create(f)
    data["requirement_input"].update(source_text="仅原件可读", attachment_file_ids=[original])
    previous = ok(review(f, ok(send(f, data))))
    source = ProjectRequirement.objects.get(pk=previous["requirement_id"])
    row = ok(
        send(
            f,
            create(
                f,
                project_name="第二份申请",
                requirement_input=None,
                source_requirement_id=source.pk,
                source_requirement_version=source.version,
            ),
        )
    )
    url = BASE + f"applications/{row['id']}"
    assert ok(f.pm.client.get(url))["requirement_input"]["source_text"] == "仅原件可读"
    assert ok(f.pm.client.get(url + "/attachments"))[0]["file_id"] == original
    ProjectInitiationRequest.objects.filter(pk=previous["id"]).update(responsible_pm=f.other.person)
    assert f.pm.client.get(BASE + f"requirements/{source.pk}").status_code in {403, 404}
    detail = ok(f.pm.client.get(url))
    assert not detail["has_application_files"]
    assert not (detail.get("requirement_input") or {}).get("source_text")
    assert f.pm.client.get(url + "/attachments").status_code == 403
    assert f.pm.client.get(url + f"/attachments/{original}?submission_round=1").status_code == 403
    assert review(f, row).status_code == 403
    ok(review(f, row, decision="RETURN", reason="重新核对来源"))


def test_joint_upload_limit_is_atomic_across_originals_and_supplements(case):
    from tests.test_pmo_project_initiation import BASE
    from tests.test_requirement_attachments import image

    from modules.integration.models import FileObject

    f = case
    ids = [
        ok(f.pm.client.post(BASE + "requirement-attachments?initiation=true", {"file": image()}))[
            "file_id"
        ]
        for _ in range(6)
    ]
    FileObject.objects.filter(pk__in=ids).update(size=9 * 1024 * 1024)
    data = create(f, append_attachment_file_ids=ids[3:])
    data["requirement_input"]["attachment_file_ids"] = ids[:3]
    assert send(f, data).status_code == 422
    assert not ProjectInitiationRequest.objects.exists()
    assert FileObject.objects.filter(pk__in=ids, owner_kind="REQUIREMENT_STAGING").count() == 6
    FileObject.objects.filter(pk=ids[0]).update(size=5 * 1024 * 1024)
    row = ok(send(f, data))
    assert len(ok(f.pm.client.get(BASE + f"applications/{row['id']}/attachments"))) == 6


def test_pre_cutover_claim_can_withdraw_and_resubmit_same_number(case, settings):
    from tests.test_requirement_flow_revision7 import action, claim

    f = case
    settings.PROJECT_UNIFIED_INITIATION_ENABLED = False
    row = ok(action(f.pm, claim(f), "submit"))
    settings.PROJECT_UNIFIED_INITIATION_ENABLED = True
    withdrawn = ok(action(f.pm, row, "withdraw", reason="调整报价时机"))
    assert withdrawn["can_edit"] and withdrawn["can_submit"]
    f.requirement.refresh_from_db()
    assert f.requirement.status == "CLAIMING"
    resubmitted = ok(
        send(
            f,
            {
                "application_id": row["id"],
                "version": withdrawn["version"],
                "action": "SUBMIT",
                "requires_trial": False,
                "quotation_timing": "DEFERRED_BEFORE_ACCEPTANCE",
                "idempotency_key": str(uuid4()),
            },
        )
    )
    approved = ok(review(f, resubmitted))
    assert approved["project_status"] == "WAITING_START"
    assert len(approved["submission_history"]) == 2
    assert (
        approved["submission_history"][0]["snapshot"]["project_name"]
        == row["snapshot"]["project_name"]
    )
    assert ApprovalTask.objects.filter(round=1, status="CANCELLED").count() == 1
    assert ApprovalTask.objects.filter(round=2, status="APPROVED").count() == 1


def test_claim_idempotency_rejects_another_version(case):
    f = case
    path = f"requirements/{f.requirement.pk}/claim"
    data = {"version": f.requirement.version, "idempotency_key": str(uuid4())}
    saved = ok(post(f.pm.client, path, data))
    assert ok(post(f.pm.client, path, data))["id"] == saved["id"]
    assert post(f.pm.client, path, {**data, "version": data["version"] + 1}).status_code == 409


def test_pmo_can_force_withdraw_submitted_subproject_and_notify_pm(case):
    from tests.test_pmo_project_initiation import BASE

    from modules.audit.models import BusinessOperation

    f = case
    f.parent.pm = f.pm.person
    f.parent.save(update_fields=["pm"])
    grant(f.pmo.user, f.pmo.person, "force_withdraw_application")
    row = ok(
        send(
            f,
            create(
                f,
                project_type="SUBPROJECT",
                parent_id=f.parent.pk,
                parent_version=f.parent.version,
            ),
        )
    )
    pmo_view = ok(f.pmo.client.get(BASE + f"applications/{row['id']}"))
    assert pmo_view["can_withdraw"] is False and pmo_view["can_force_withdraw"] is True
    assert (
        post(
            f.pmo.client,
            f"applications/{row['id']}/withdraw",
            {"version": row["version"], "reason": "越权普通撤回"},
        ).status_code
        == 403
    )
    withdrawn = ok(
        post(
            f.pmo.client,
            f"applications/{row['id']}/force-withdraw",
            {"version": row["version"], "reason": "主项目范围调整"},
        )
    )
    assert withdrawn["status"] == "WITHDRAWN"
    assert withdrawn["can_force_withdraw"] is False
    assert ok(f.pm.client.get(BASE + f"applications/{row['id']}"))["can_edit"] is False
    assert ApprovalTask.objects.get(pk=row["todo_id"]).status == "CANCELLED"
    event = BusinessOperation.objects.get(action="application.withdrawn", object_id=row["id"])
    assert event.acting_mode == "PMO_INTERVENTION"
    assert event.on_behalf_of_person_id == f.pm.person.pk
    assert set(event.deliveries.values_list("channel", flat=True)) == {"IN_APP", "FEISHU"}


def test_returned_quotation_only_review_records_review_edited_intervention(case):
    from modules.audit.models import BusinessOperation

    f = case
    grant(f.pmo.user, f.pmo.person, "perform_project_quotation")
    row = ok(send(f, create(f)))
    price = {"pricing_method": "计件", "unit_price": "2.17", "currency": "CNY"}
    returned = ok(
        review(
            f,
            row,
            decision="RETURN",
            reason="请核对交付周期与单价",
            business_changes={"quotation": price},
            edit_reason="补充建议单价",
        )
    )
    assert returned["status"] == "RETURNED"
    edited = BusinessOperation.objects.get(action="application.review_edited", object_id=row["id"])
    assert edited.acting_mode == "PMO_INTERVENTION"
    assert set(edited.deliveries.values_list("channel", flat=True)) == {"IN_APP"}
    decided = BusinessOperation.objects.get(action="application.returned", object_id=row["id"])
    assert decided.acting_mode == "SHARED_POOL_CLAIM"


def test_application_detail_projects_business_customer_code_in_requirement_input(case):
    from tests.test_pmo_project_initiation import BASE

    from modules.annotation.models import Customer

    f = case
    f.requirement.customer.customer_code = "KH000039"
    f.requirement.customer.save(update_fields=["customer_code"])
    row = ok(send(f, create(f)))
    detail = ok(f.pm.client.get(BASE + f"applications/{row['id']}"))
    assert detail["requirement_input"]["customer_code"] == "KH000039"

    # Also verify legacy applications without customer_code stored in details still resolve it,
    # even when the requirement customer differs from the project snapshot customer.
    other_customer = Customer.objects.create(
        customer_code="KH009999",
        customer_name="历史来源客户",
        project_prefix="HIS",
    )
    app = ProjectInitiationRequest.objects.get(pk=row["id"])
    app.details["source_snapshot"].pop("customer_code", None)
    app.details["requirement_input"].pop("customer_code", None)
    app.details["requirement_input"]["customer_id"] = other_customer.pk
    app.save(update_fields=["details"])

    legacy_detail = ok(f.pm.client.get(BASE + f"applications/{row['id']}"))
    assert legacy_detail["requirement_input"]["customer_code"] == "KH009999"
