"""人员地点接入底座：准备服务只校验，不保存、不代表审批通过。"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated

from ..models import Person
from ..work_location_schemas import WorkLocationPreparationInput


@transaction.atomic
def prepare_person_work_location(actor, person_id, payload):
    """人员办理调用前可预检；实际写入时仍要重验权限、版本、日期和审批证据。"""
    # 服务间延迟导入，避免IAM启动时加载HR形成循环。
    from modules.iam.services import business_object_scope, business_read_scope
    from modules.organization import services as organization

    organization.lock_structure_mutation()
    # 必须同时可看、可改目标人员；仅有人事角色名称不能放行。
    view = business_read_scope(actor, "hr.view_people")
    edit = business_object_scope(actor, "hr.edit_person")
    person = get_object_or_404(
        Person.objects.select_for_update().filter(view.people_filter(), edit.people_filter()),
        pk=person_id,
    )
    data = validated(WorkLocationPreparationInput, payload)
    if person.assignment_version != data["expected_assignment_version"]:
        raise HttpError(409, "人员任职已变化，请重新读取核对")
    if (
        person.status != "ACTIVE"
        or person.person_type != "INTERNAL"
        or person.employment_status not in (None, "EMPLOYED")
        or person.company_id is None
    ):
        raise HttpError(409, "人员状态或公司归属待核对，不能准备地点办理")
    location = organization.work_location_for_business(
        actor,
        data["work_location_id"],
        business_day=data["business_day"],
    )
    return {
        "person_id": person.pk,
        "assignment_version": person.assignment_version,
        "current_location_id": person.work_location_ref_id,
        "legacy_location_text": person.work_location,
        "proposed_location": location,
        # 返回校验结果不是写权限、审批证据或可重复使用的提交令牌。
        "ready_to_apply": False,
        "blocked_reason": "onboarding_or_verified_approval_required",
    }


def apply_approved_work_location_change(evidence_id):
    """接同事审批证据的保留入口，当前一律拒绝，不接受自报APPROVED或任意JSON。"""
    # 待对接：信息变更审批定义、本人身份控件、地点稳定映射、生效日期、
    # 集成主体权限、重复事件、撤回和迟到处理。确认后复用现有证据核验框架。
    # 不通过新增环境变量或调用参数打开，避免测试占位误变成生产写入。
    raise HttpError(409, "工作地点审批映射尚未确认，暂不执行人员地点变更")
