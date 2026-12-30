"""Approved recruitment aggregate. External delivery is a separate durable intent."""

import hashlib
import json
from contextlib import contextmanager
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db import connection, transaction
from django.db.models import OuterRef, Q, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.approval import services as approval
from modules.audit.services import record_business_operation
from modules.iam.services import (
    active_person_id,
    business_authorization_summary,
    business_permission_scope,
    business_permissions_enabled,
    existing_rights_employment,
)
from modules.organization.models import Organization, Position, WorkLocation
from modules.organization.services import (
    ValidityMode,
    position_is_selectable,
    resource_is_selectable,
)

from ..models import (
    EmploymentAssignment,
    Person,
    RecruitmentAssignmentBatch,
    RecruitmentDelivery,
    RecruitmentRequest,
    RecruitmentRequestEvent,
    RecruitmentRequestRevision,
)
from ..recruitment_schemas import (
    RecruitmentAssign,
    RecruitmentReassign,
    RecruitmentResubmit,
    RecruitmentReview,
    RecruitmentSubmit,
)

SHANGHAI = ZoneInfo("Asia/Shanghai")
FIXED_OPTIONS = {
    "capability_direction": [
        "社科心理",
        "中文教育",
        "影视",
        "代码",
        "外语",
        "垂类专业",
        "数理CS",
        "AI",
    ],
    "priority": ["高优-1级", "次优-2级", "常规招聘"],
    "employment_types": ["实习", "全职", "兼职"],
    "currently_employed": ["不限", "是", "否"],
    "majors": [
        "不限",
        "哲学类",
        "经济学类",
        "法学类",
        "教育学类",
        "文学类",
        "历史学类",
        "理学类",
        "工学类",
        "农学类",
        "医学类",
        "管理类",
        "艺术学类",
        "交叉学科类",
        "音频类",
    ],
    "institution_levels": [
        "不限",
        "985",
        "211",
        "一本及以上",
        "艺术院校",
        "双一流院校",
        "留学",
        "国内外名校",
        "公办本科",
        "大专及以下",
    ],
    "keywords": [
        "不限",
        "数据评测",
        "AI 数据评测",
        "模型评测",
        "算法评测",
        "数据集评测",
        "标注评测",
        "语料评测",
        "效果评测",
        "质量评测",
        "合规评测",
        "方言",
        "asr",
        "文本评测",
        "agent",
        "大模型音频生成评测",
    ],
    "gender": ["不限", "男", "女"],
    "job_hopping": ["不限", "5 年少于 3 份工作", "平均每份工作大于 1 年"],
    "education": ["不限", "初中及以下", "中专 / 中技", "高中", "大专", "本科", "硕士", "博士"],
    "experience": [
        "不限",
        "在校应届",
        "25 年毕业",
        "26 年毕业",
        "28 年后毕业",
        "1 年以内",
        "1-3 年",
        "3-5 年",
        "5-10 年",
        "10 年以上",
    ],
    "byte_account": ["是", "否", "马甲"],
    "confidentiality": ["L1", "L2", "L3", "L4"],
}
EXPERIENCE_OPTION_SOURCES = [
    "不限",
    "在校应届",
    "25 年毕业",
    "26 年毕业",
    "28 年后毕业",
    "1 年以内",
    "1-3 年",
    "3-5 年",
    "3-5 年",
    "5-10 年",
    "10 年以上",
]
DEPARTMENT_NAME_ALIASES = {"智能产品方案部": "AI产品与应用部"}
FIELD_LABELS = {
    "department_id": "申请部门",
    "work_location_ids": "工作地点",
    "position_id": "岗位",
    "ownership_type": "需求归属类型",
    "ownership_id": "需求归属",
    "capability_direction": "能力方向",
    "project_overview": "项目概览",
    "priority": "申请优先级",
    "headcount": "人数",
    "earliest_entry_date": "最早入项时间",
    "deadline": "截止入项时间",
    "employment_types": "用工类型",
    "age": "年龄",
    "currently_employed": "是否在职",
    "majors": "专业",
    "institution_levels": "院校层次",
    "keywords": "关键词",
    "gender": "性别",
    "job_hopping": "跳槽频率",
    "education": "学历要求",
    "experience": "经验要求",
    "written_test": "招聘笔试题",
    "test_answer": "测试答案",
    "test_reviewer_ids": "测试题审核人",
    "byte_account": "是否开通字节账号",
    "confidentiality": "职场密级要求",
    "network_security": "项目网络安全要求",
    "workplace_details": "工作地点（是否驻场等）",
    "face_verification": "是否需要人脸验证",
    "own_equipment": "有无需要自带设备（耳机、电脑等）",
    "remarks": "其他特殊要求备注",
}


def _field_label(key: str) -> str:
    return FIELD_LABELS.get(key, key)


def _recruitment_department_name(name):
    return DEPARTMENT_NAME_ALIASES.get(name, name)


CONDITIONAL = [
    "project_overview",
    "written_test",
    "test_answer",
    "test_reviewer_ids",
    "byte_account",
    "confidentiality",
    "network_security",
    "workplace_details",
    "face_verification",
    "own_equipment",
]


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def _lock(key):
    lock_id = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_id])


def _scope(actor, action):
    if not actor.is_active or getattr(actor, "is_integration_principal", False):
        return "none"
    code = "hr." + action
    if business_permissions_enabled():
        return business_permission_scope(actor, code)
    return "all" if actor.has_perm(code) else "none"


def _scope_allows_applicant(scope, actor_id, applicant_id):
    own = actor_id == applicant_id
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def _managed_department_ids(actor, *, company_id=None):
    query = Organization.objects.filter(
        manager_user=actor, status="ACTIVE", organization_type="DEPARTMENT", deleted_at__isnull=True
    )
    if company_id is not None:
        query = query.filter(company_id=company_id)
    return set(query.values_list("pk", flat=True))


def _submit_explicitly_denied(actor):
    if not business_permissions_enabled():
        return False
    denied = business_authorization_summary(actor, granular=True)["denied_scopes"].get(
        "hr.submit_recruitment_request", ()
    )
    return "self" in denied or "all" in denied


def _can_submit(actor):
    if not _scope_allows_applicant(_scope(actor, "view_recruitment_requests"), actor.pk, actor.pk):
        return False
    if _scope_allows_applicant(_scope(actor, "submit_recruitment_request"), actor.pk, actor.pk):
        return True
    return bool(_managed_department_ids(actor)) and not _submit_explicitly_denied(actor)


def _visible_scope(rows, actor, scope, manager):
    if scope == "all" and manager:
        return rows
    if scope == "all_except_self":
        return rows.exclude(applicant=actor) if manager else rows.none()
    if scope in {"self", "all"}:
        return rows.filter(applicant=actor)
    return rows.none()


def _current_assignments(person_id):
    return _current_assignments_for_people([person_id])


def _current_assignments_for_people(person_ids):
    today = timezone.now().astimezone(SHANGHAI).date()
    return (
        EmploymentAssignment.objects.filter(
            person_id__in=person_ids,
            status="ACTIVE",
            is_primary=True,
            effective_from__lte=today,
            organization__status="ACTIVE",
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=today))
        .select_related("organization", "position")
    )


def _assignment(actor):
    person_id = active_person_id(actor)
    # The actor's own assignment: a LEAVING actor keeps it until the access cutoff.
    person = Person.objects.filter(
        existing_rights_employment(timezone.now()), pk=person_id, status="ACTIVE"
    ).first()
    rows = list(_current_assignments(person_id)) if person else []
    if len(rows) != 1:
        raise HttpError(422, "当前员工必须具有唯一有效主任职，请联系人员管理员核对")
    return person, rows[0]


def _configured_id(setting, model, name_field, name, *, company_id=None):
    configured = getattr(settings, setting, None)
    if configured:
        return configured
    filters = {name_field: name, "status": "ACTIVE"}
    if hasattr(model, "deleted_at"):
        filters["deleted_at__isnull"] = True
    if company_id is not None and hasattr(model, "company_id"):
        filters["company_id"] = company_id
    ids = list(model.objects.filter(**filters).values_list("pk", flat=True)[:2])
    return ids[0] if len(ids) == 1 else None


def recruitment_manager_eligible(actor):
    person_id = active_person_id(actor)
    person = Person.objects.filter(
        existing_rights_employment(timezone.now()), pk=person_id, status="ACTIVE"
    ).first()
    if not person:
        return False
    assignments = list(_current_assignments(person_id))
    if len(assignments) != 1:
        return False
    position_id = _configured_id(
        "RECRUITMENT_MANAGER_POSITION_ID",
        Position,
        "position_name",
        "招聘经理",
        company_id=assignments[0].company_id,
    )
    if (
        not position_id
        or not Position.objects.filter(
            pk=position_id, status="ACTIVE", deleted_at__isnull=True
        ).exists()
    ):
        return False
    return assignments[0].position_id == position_id


def recruitment_manager_eligibilities(actors):
    """请求内批量岗位资格，与单人判断共用当前主任职条件。"""
    from modules.iam.services import active_person_ids

    actors = list(actors)
    result = dict.fromkeys((actor.pk for actor in actors), False)
    if not actors:
        return result
    links = active_person_ids(actors)
    people = list(
        Person.objects.filter(
            existing_rights_employment(timezone.now()), pk__in=links.values(), status="ACTIVE"
        ).values_list("pk", flat=True)
    )
    assignments = list(_current_assignments_for_people(people))
    by_person = {}
    for assignment in assignments:
        by_person.setdefault(assignment.person_id, []).append(assignment)
    configured = getattr(settings, "RECRUITMENT_MANAGER_POSITION_ID", None)
    if configured:
        active_configured = (
            configured
            if Position.objects.filter(
                pk=configured, status="ACTIVE", deleted_at__isnull=True
            ).exists()
            else None
        )
        position_by_company = None
    else:
        company_ids = {rows[0].company_id for rows in by_person.values() if len(rows) == 1}
        position_by_company = {}
        if company_ids:
            filters = {
                "position_name": "招聘经理",
                "status": "ACTIVE",
                "company_id__in": company_ids,
            }
            if hasattr(Position, "deleted_at"):
                filters["deleted_at__isnull"] = True
            matched = {}
            for pk, cid in Position.objects.filter(**filters).values_list("pk", "company_id"):
                matched.setdefault(cid, []).append(pk)
            position_by_company = {cid: pks[0] for cid, pks in matched.items() if len(pks) == 1}
        active_configured = None
    for actor_id, person_id in links.items():
        rows = by_person.get(person_id, [])
        if len(rows) != 1:
            continue
        assignment = rows[0]
        target_id = (
            active_configured if configured else position_by_company.get(assignment.company_id)
        )
        if target_id and assignment.position_id == target_id:
            result[actor_id] = True
    return result


def _manager(actor, action):
    return recruitment_manager_eligible(actor) and _scope(actor, action) == "all"


def _require_manager(actor, action):
    if not _manager(actor, action):
        raise PermissionDenied("需要招聘经理岗位及相应角色操作权限")


def _conditional(department_id):
    ids = getattr(settings, "RECRUITMENT_CONDITIONAL_DEPARTMENT_IDS", {})
    current = Organization.objects.filter(
        pk=department_id, status="ACTIVE", deleted_at__isnull=True
    ).first()
    ancestors = set()
    if current:
        # Only inherit through active departments belonging to the applicant's company.
        parents = dict(
            Organization.objects.filter(
                company_id=current.company_id,
                status="ACTIVE",
                organization_type="DEPARTMENT",
                deleted_at__isnull=True,
            ).values_list("pk", "parent_id")
        )
        while department_id in parents:
            if department_id in ancestors:
                raise HttpError(422, "申请部门层级存在循环，请联系组织管理员核对")
            ancestors.add(department_id)
            department_id = parents[department_id]

    def department(name):
        return ids.get(name) or _configured_id(
            "_UNUSED_RECRUITMENT_DEPARTMENT",
            Organization,
            "organization_name",
            name,
            company_id=current.company_id if current else None,
        )

    technical = bool(ancestors & {department("开发部"), department("AI数据交付中心")})
    equipment = bool(ancestors & {department("AI数据交付中心"), department("IT部")})
    visible = [key for key in CONDITIONAL if (equipment if key == "own_equipment" else technical)]
    return visible, ["project_overview", "confidentiality"] if technical else []


def validate_recruitment_form(form, *, conditional_fields, required_fields):
    data = form.model_dump(mode="json")
    for key in CONDITIONAL:
        if key not in conditional_fields:
            data[key] = [] if key == "test_reviewer_ids" else ""
    for key, value in data.items():
        if isinstance(value, str):
            data[key] = value.strip()
    for key in ["age", *required_fields]:
        if not data[key]:
            raise HttpError(422, f"{_field_label(key)} 为必填项")
    for key, choices in FIXED_OPTIONS.items():
        if key in CONDITIONAL and key not in conditional_fields:
            continue
        value = data[key]
        if isinstance(value, list):
            if not value or any(item not in choices for item in value):
                raise HttpError(422, f"{_field_label(key)} 包含无效选项或未填写")
            if "不限" in value and len(set(value)) > 1:
                raise HttpError(422, f"{_field_label(key)} 的不限选项不能与其他选项同时选择")
            data[key] = list(dict.fromkeys(value))
        elif value not in choices and (value or key not in CONDITIONAL):
            raise HttpError(422, f"{_field_label(key)} 选项无效")
    for key in ("project_overview", "written_test"):
        if data[key]:
            try:
                URLValidator(schemes=["http", "https"])(data[key])
                hostname = (urlsplit(data[key]).hostname or "").lower()
                if hostname == "localhost":
                    raise ValidationError("localhost hostname is not allowed")
            except ValidationError as error:
                raise HttpError(422, f"{_field_label(key)} 必须是有效HTTP或HTTPS链接") from error
    today = timezone.now().astimezone(SHANGHAI).date()
    if form.deadline < today or form.deadline < form.earliest_entry_date:
        raise HttpError(422, "截止日期须为今天或未来日期，且不得早于最早入项日期")
    if not data["work_location_ids"]:
        raise HttpError(422, "请选择工作地点")
    for key, value in data.items():
        if isinstance(value, str) and len(value) > 10000:
            raise HttpError(422, f"{_field_label(key)} 超出最大长度")
    return data


def _projects(actor):
    from modules.annotation.models import Project
    from modules.iam.services import project_permission_scope

    scope = project_permission_scope(actor, "annotation.view_project")
    rows = Project.objects.filter(is_legacy=False)
    if scope == "none":
        return rows.none()
    if scope == "self":
        return rows.filter(pm_id=active_person_id(actor))
    if scope == "all_except_self":
        return rows.exclude(pm_id=active_person_id(actor))
    return rows


def _project_established(project, *, approved_ids=None):
    from modules.annotation.models import ProjectInitiationRequest

    return bool(
        project.first_started_at
        or (
            project.pk in approved_ids
            if approved_ids is not None
            else ProjectInitiationRequest.objects.filter(
                project=project, status="APPROVED"
            ).exists()
        )
        or project.status
        in {
            "ESTABLISHED",
            "WAITING_START",
            "OPERATING",
            "PAUSED",
            "DELIVERY_COMPLETED",
            "STAGE_DELIVERED",
            "FINAL_DELIVERED",
            "ACCEPTING",
            "SETTLING",
        }
    )


def _trial_failed_project_ids(project_ids):
    from modules.annotation.models import Project, ProjectTrial

    if not project_ids:
        return set()
    failed = set(
        ProjectTrial.objects.filter(project_id__in=project_ids)
        # 新版登记后尚可撤回或改组，只有完结才结束招聘。旧流程维持原有判断。
        .filter(
            Q(status="FAILED")
            | Q(failure_flow="", result="FAILURE")
            | Q(failure_flow="", status="RETROSPECTIVE")
        )
        .values_list("project_id", flat=True)
    )
    failed |= set(
        Project.objects.filter(pk__in=project_ids, status__in=["TRIAL_FAILED", "RETROSPECTIVE"])
        .filter(Q(trial__isnull=True) | Q(trial__failure_flow=""))
        .values_list("pk", flat=True)
    )
    return failed


def _completed_project_ids(project_ids):
    from modules.annotation.models import AcceptanceBatch, QuotationAdjustment

    if not project_ids:
        return set()
    final_ok = set(
        AcceptanceBatch.objects.filter(
            project_id__in=project_ids,
            is_final=True,
            status="ACCEPTED",
            billing_request__status="COMPLETED",
        )
        .filter(Q(workflow_version=1) | Q(effective_at__isnull=False))
        .values_list("project_id", flat=True)
    )
    if not final_ok:
        return set()
    incomplete_batches = set(
        AcceptanceBatch.objects.filter(project_id__in=final_ok, status="ACCEPTED")
        .filter(Q(billing_request__isnull=True) | ~Q(billing_request__status="COMPLETED"))
        .values_list("project_id", flat=True)
    )
    open_adjustments = set(
        QuotationAdjustment.objects.filter(project_id__in=final_ok, status="OPEN").values_list(
            "project_id", flat=True
        )
    )
    return final_ok - incomplete_batches - open_adjustments


def recruitment_project_completed(project_id):
    return project_id in _completed_project_ids({project_id})


def _failed_trial_ids(trial_ids):
    from modules.annotation.models import ProjectTrial

    if not trial_ids:
        return set()
    return set(
        ProjectTrial.objects.filter(pk__in=trial_ids)
        .filter(
            Q(status="FAILED")
            | Q(failure_flow="", result="FAILURE")
            | Q(failure_flow="", status="RETROSPECTIVE")
            | Q(failure_flow="", project__status__in=["TRIAL_FAILED", "RETROSPECTIVE"])
        )
        .values_list("pk", flat=True)
    )


def recruitment_trial_failed(*, project_id=None, trial_id=None):
    return bool(
        (trial_id is not None and _failed_trial_ids({trial_id}))
        or (project_id is not None and _trial_failed_project_ids({project_id}))
    )


def _end_reasons(rows, now=None):
    """单条办理和当页查询共用相同的结束条件及优先级。"""
    today = (now or timezone.now()).astimezone(SHANGHAI).date()
    reasons = {row.pk: "DEADLINE" for row in rows if row.deadline < today}
    pending = [row for row in rows if row.pk not in reasons]
    failed_trials = _failed_trial_ids({row.trial_id for row in pending if row.trial_id})
    failed_projects = _trial_failed_project_ids(
        {row.project_id for row in pending if row.project_id}
    )
    reasons.update(
        (row.pk, "TRIAL_FAILED")
        for row in pending
        if row.trial_id in failed_trials or row.project_id in failed_projects
    )
    pending = [row for row in pending if row.project_id and row.pk not in reasons]
    completed = _completed_project_ids({row.project_id for row in pending})
    reasons.update(
        (row.pk, "FINAL_ACCEPTANCE_INVOICED") for row in pending if row.project_id in completed
    )
    return reasons


def recruitment_end_reason(row, now=None):
    return _end_reasons([row], now).get(row.pk, "")


def _event(row, action, actor=None, key=None, **details):
    from modules.iam.services import user_display_names

    details["actor_name"] = (
        user_display_names([actor.pk]).get(actor.pk, "姓名未维护") if actor else "系统"
    )
    RecruitmentRequestEvent.objects.create(
        request=row,
        action=action,
        actor=actor,
        version=row.version,
        idempotency_key=key,
        details=details,
    )
    record_business_operation(
        actor=actor,
        action="hr.recruitment_request." + action.lower(),
        object_type="recruitment_request",
        object_id=row.pk,
        after={"version": row.version, "status": row.status, **details},
    )


@transaction.atomic
def end_recruitment_request(row, now=None):
    return _end_request(row, now=now)


def _end_request(row, *, now=None, manual_close_actor=None):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [78291, row.pk])
    row = RecruitmentRequest.objects.select_for_update().get(pk=row.pk)
    reason = "PROJECT_CLOSED" if manual_close_actor else recruitment_end_reason(row, now)
    if row.status == "ENDED" or not reason:
        return row
    row.previous_status = row.status
    row.status = "ENDED"
    row.ended_at = now or timezone.now()
    row.end_reason = reason
    row.save(update_fields=["previous_status", "status", "ended_at", "end_reason", "updated_at"])
    approval.finish_business_task(
        approval_type="RECRUITMENT_REQUEST",
        object_id=row.pk,
        actor_id=manual_close_actor.pk if manual_close_actor else None,
        status="CANCELLED",
        at=row.ended_at,
    )
    row.deliveries.filter(operation="CREATE", record_id="").filter(
        Q(status="PENDING", started_at__isnull=True) | Q(status="FAILED")
    ).update(status="STOPPED", error_code=reason, responded_at=row.ended_at)
    if (
        not row.external_record_id
        and not row.deliveries.filter(
            operation="CREATE", status__in=["PENDING", "RUNNING", "UNKNOWN"]
        ).exists()
    ):
        row.deliveries.filter(record_id="").filter(
            Q(status="PENDING", started_at__isnull=True) | Q(status="FAILED")
        ).update(status="STOPPED", error_code=reason, responded_at=row.ended_at)
    _event(
        row, "ENDED", actor=manual_close_actor, reason=reason, previous_status=row.previous_status
    )
    return row


@transaction.atomic
def terminate_project_recruitment_requests(
    project_id=None, *, trial_id=None, manual_close_actor=None
):
    if manual_close_actor:
        from modules.annotation.models import ProjectManualClosure

        if (
            trial_id is not None
            or not ProjectManualClosure.objects.filter(
                project_id=project_id,
                project__status="CLOSED",
                history__changed_by_id=manual_close_actor.pk,
            ).exists()
        ):
            raise PermissionDenied
    filters = Q()
    if project_id is not None:
        filters |= Q(project_id=project_id)
    if trial_id is not None:
        filters |= Q(trial_id=trial_id)
    if not filters:
        return 0
    count = 0
    for row in RecruitmentRequest.objects.filter(filters).exclude(status="ENDED").iterator():
        ended = _end_request(row, manual_close_actor=manual_close_actor)
        count += int(ended.status == "ENDED")
    return count


def _hr_people(*, company_id=None):
    from django.db.models import F

    from modules.iam.services import access_ended_person_ids

    department_id = _configured_id(
        "RECRUITMENT_HR_DEPARTMENT_ID",
        Organization,
        "organization_name",
        "人才开发部",
        company_id=company_id,
    )
    now = timezone.now()
    today = now.astimezone(SHANGHAI).date()
    if not department_id:
        return Person.objects.none()
    assignments = EmploymentAssignment.objects.filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=today),
        organization_id=department_id,
        organization__status="ACTIVE",
        position__status="ACTIVE",
        is_primary=True,
        status="ACTIVE",
        effective_from__lte=today,
    )
    query = Person.objects.filter(
        status="ACTIVE",
        employment_status="EMPLOYED",
        person_type="INTERNAL",
        pk__in=assignments.values("person_id"),
        userpersonlink__user__is_active=True,
        userpersonlink__user__is_integration_principal=False,
        userpersonlink__user__integration_authorities__isnull=True,
    ).exclude(pk__in=access_ended_person_ids(now))
    if business_permissions_enabled():
        query = query.filter(
            userpersonlink__user__logingrant__is_active=True,
            userpersonlink__user__logingrant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
            userpersonlink__user__logingrant__employee_no=F("employee_no"),
        )
    return query.distinct()


def _require_project_context(actor, project_id):
    if type(project_id) is not int or project_id <= 0:
        raise HttpError(422, "项目编号无效")
    if _project_delegated(actor, project_id):
        from modules.annotation.models import Project

        return get_object_or_404(Project, pk=project_id, is_legacy=False)
    return get_object_or_404(_projects(actor), pk=project_id)


def _project_delegated(actor, project_id):
    from modules.annotation.services import member_project_ids

    return project_id is not None and project_id in member_project_ids(actor, "recruitment")


def project_recruitment_progress(actor, project_id, *, offset, limit):
    from modules.annotation.services import member_project_ids
    from modules.iam.services import project_authorization_summary

    if project_id not in member_project_ids(actor, "recruitment_read"):
        raise PermissionDenied
    rows = RecruitmentRequest.objects.filter(project_id=project_id).order_by("-updated_at", "-pk")
    denied = project_authorization_summary(actor, granular=True)["denied_scopes"].get(
        "hr.view_recruitment_requests", ()
    )
    if "all" in denied:
        raise PermissionDenied
    if "self" in denied:
        rows = rows.exclude(applicant=actor)
    if "all_except_self" in denied:
        rows = rows.filter(applicant=actor)
    today = timezone.localdate(timezone=SHANGHAI)
    completed = recruitment_project_completed(project_id)
    return {
        "count": rows.count(),
        "items": [
            {
                "id": pk,
                "label": f"招聘 #{pk}",
                "status": "ENDED" if completed or deadline < today else status,
                "updated_at": updated,
            }
            for pk, status, deadline, updated in rows.values_list(
                "pk", "status", "deadline", "updated_at"
            )[offset : offset + limit]
        ],
    }


def _lock_submission_projects(actor, command, *, request_id=None):
    from modules.annotation.services import lock_recruitment_projects
    from modules.organization.services import lock_structure_mutation

    projects = {command.context_project_id} if command.context_project_id is not None else set()
    if command.form.ownership_type == "PROJECT":
        projects.add(command.form.ownership_id)
    if projects or request_id is not None:
        # Match project role edits: structure -> project(s) -> HR request.
        lock_structure_mutation()
        if request_id is not None:
            original = (
                RecruitmentRequest.objects.filter(pk=request_id, applicant=actor)
                .values_list("project_id", flat=True)
                .first()
            )
            if original is not None:
                projects.add(original)
        if projects:
            lock_recruitment_projects(projects)


def _work_locations(today):
    items = [
        {"id": row.pk, "name": row.name}
        for row in WorkLocation.objects.filter(deleted_at__isnull=True, status="IN_USE").order_by(
            "name", "pk"
        )
        if resource_is_selectable(
            business_enabled=True,
            mode=ValidityMode(row.validity_mode),
            business_day=today,
            valid_from=row.valid_from,
            valid_until=row.valid_until,
        )
    ]
    return items or getattr(settings, "RECRUITMENT_WORK_LOCATIONS", [])


def _trial_context_project(trial_id):
    from modules.annotation.models import ProjectTrial

    trial = ProjectTrial.objects.select_related("project").filter(pk=trial_id).first()
    if not trial or not trial.project_id or trial.project.is_legacy:
        raise HttpError(404, "试标记录不存在")
    return trial


def _application_context(actor, project_id, trial_id):
    """Resolve project, trial, submit access and whether project-specific grants apply."""
    from modules.annotation.models import Project
    from modules.annotation.services import can_submit_project_recruitment

    if trial_id is not None:
        trial = _trial_context_project(trial_id)
        if project_id is not None and trial.project_id != project_id:
            raise HttpError(422, "试标记录与当前项目不匹配")
        project_id = trial.project_id
    else:
        trial = None
    if project_id is None:
        return None, None, _can_submit(actor), False
    if type(project_id) is not int or project_id <= 0:
        raise HttpError(422, "项目编号无效")
    if not business_permissions_enabled():
        return _require_project_context(actor, project_id), trial, _can_submit(actor), False

    project = (
        trial.project
        if trial
        else get_object_or_404(
            Project.objects.select_related("trial"), pk=project_id, is_legacy=False
        )
    )
    allowed = can_submit_project_recruitment(actor, project, trial_id=trial_id)
    if allowed and project.status == "TRIAL":
        trial = project.trial
    return project, trial, allowed, True


def _submission_context(actor, command, *, resubmit=False, replay=None):
    project_id = command.context_project_id
    if not resubmit and command.source in {"TRIAL", "PROJECT"} and project_id is None:
        if command.form.ownership_type != "PROJECT":
            raise HttpError(422, "招聘提报必须归属当前项目")
        project_id = command.form.ownership_id
    project, trial, allowed, project_grants = _application_context(
        actor, project_id, command.context_trial_id
    )
    if project is not None and (
        command.form.ownership_type != "PROJECT" or command.form.ownership_id != project.pk
    ):
        raise HttpError(422, "招聘提报必须归属当前项目")
    if replay is not None and project is not None:
        # A retry may cross the end of the trial. Its stage comes from the saved
        # request, and access to that same project and operation must still hold.
        if replay.project_id != project.pk or command.context_trial_id not in (
            None,
            replay.trial_id,
        ):
            raise PermissionDenied
        if project_grants:
            from modules.annotation.services import can_submit_project_recruitment

            if not can_submit_project_recruitment(
                actor, project, trial_id=replay.trial_id, replay=True
            ):
                raise PermissionDenied
            return command, allowed
    if not allowed:
        raise PermissionDenied
    if not resubmit and command.source == "TRIAL" and not trial:
        if project_grants:
            raise HttpError(422, "当前项目不在试标阶段")
        trial = getattr(project, "trial", None)
    command = command.model_copy(
        update={
            "context_project_id": project.pk if project else None,
            "context_trial_id": trial.pk if trial else None,
        }
    )
    return command, allowed


def recruitment_request_options(actor, *, project_id=None, trial_id=None):
    from modules.annotation.models import ProjectInitiationRequest

    project, trial, allowed, _ = _application_context(actor, project_id, trial_id)
    if not allowed and _scope(actor, "view_recruitment_requests") == "none":
        raise PermissionDenied
    if project is not None and not allowed:
        _require_project_context(actor, project.pk)
    person, assignment = _assignment(actor)
    company_id = assignment.company_id
    company_valid = (
        company_id is not None
        and Organization.objects.filter(
            pk=company_id,
            organization_type="COMPANY",
            status="ACTIVE",
        ).exists()
    )
    if (
        not company_valid
        or person.company_id != company_id
        or assignment.organization.company_id != company_id
    ):
        raise HttpError(
            422, "当前员工、主任职及申请部门的公司归属须一致且有效，请联系人员管理员核对"
        )
    visible, required = _conditional(assignment.organization_id)
    # Positions are company-level resources. Recruitment scope does not grant
    # access to positions owned by another company.
    positions = Position.objects.filter(status="ACTIVE", company_id=company_id)
    position_context = {"departments": {row.pk: row for row in Organization.objects.all()}}
    position_context["companies"] = [
        row
        for row in position_context["departments"].values()
        if row.organization_type == "COMPANY"
    ]
    projects = [project] if project is not None else list(_projects(actor))
    project_ids = {project.pk for project in projects}
    approved_ids = set(
        ProjectInitiationRequest.objects.filter(
            project_id__in=project_ids, status="APPROVED"
        ).values_list("project_id", flat=True)
    )
    failed_trial_ids = _trial_failed_project_ids(project_ids)
    completed_ids = _completed_project_ids(project_ids)
    ownerships = [
        {"type": "PROJECT", "id": p.pk, "name": p.project_name}
        for p in projects
        if p.status != "CLOSED"
        and _project_established(p, approved_ids=approved_ids)
        and p.pk not in failed_trial_ids
        and p.pk not in completed_ids
    ]
    departments = Organization.objects.filter(
        organization_type="DEPARTMENT", status="ACTIVE", company_id=company_id
    )
    if _scope(actor, "submit_recruitment_request") != "all":
        allowed_depts = {assignment.organization_id} | _managed_department_ids(
            actor, company_id=company_id
        )
        departments = departments.filter(pk__in=allowed_depts)
    ownerships.extend(
        {
            "type": "DEPARTMENT",
            "id": department.pk,
            "name": _recruitment_department_name(department.organization_name),
        }
        for department in departments
    )
    capabilities = _capabilities(actor, base=_capability_base(actor, allowed))
    if project is not None:
        ownerships = [
            item for item in ownerships if item["type"] == "PROJECT" and item["id"] == project.pk
        ]
        trial_blocked = trial is not None and recruitment_trial_failed(trial_id=trial.pk)
        capabilities["can_submit"] = allowed and bool(ownerships) and not trial_blocked
    today = timezone.localdate(timezone=SHANGHAI)
    return dict(
        applicant_id=person.pk,
        applicant_name=person.name,
        department_id=assignment.organization_id,
        department_name=_recruitment_department_name(assignment.organization.organization_name),
        conditional_fields=visible,
        required_conditional_fields=required,
        fixed_options=FIXED_OPTIONS,
        positions=[
            {"id": p.pk, "name": p.position_name, "department_id": p.department_id}
            for p in positions
            if position_is_selectable(p, today, context=position_context)
        ],
        work_locations=_work_locations(today),
        ownerships=ownerships,
        reviewers=[
            {"id": p.pk, "name": p.name}
            for p in Person.objects.filter(
                status="ACTIVE",
                employment_status="EMPLOYED",
                person_type="INTERNAL",
                company_id=company_id,
            )
        ],
        hr_people=[{"id": p.pk, "name": p.name} for p in _hr_people(company_id=company_id)]
        if _manager(actor, "assign_recruitment_request")
        else [],
        capabilities=capabilities,
    )


def _snapshot(actor, form, at, *, project_id=None, trial_id=None):
    options = recruitment_request_options(actor, project_id=project_id, trial_id=trial_id)
    if not options["capabilities"]["can_submit"]:
        raise PermissionDenied
    if form.department_id != options["department_id"]:
        raise HttpError(409, "申请部门已发生变化，请刷新并复核表单")
    data = validate_recruitment_form(
        form,
        conditional_fields=options["conditional_fields"],
        required_fields=options["required_conditional_fields"],
    )
    position = next((p for p in options["positions"] if p["id"] == form.position_id), None)
    owner = next(
        (
            p
            for p in options["ownerships"]
            if p["id"] == form.ownership_id and p["type"] == form.ownership_type
        ),
        None,
    )
    if not position or not owner:
        raise HttpError(422, "岗位或需求归属无权访问、未立项或已结束")
    if (
        form.ownership_type == "DEPARTMENT"
        and position.get("department_id") is not None
        and position["department_id"] != form.ownership_id
    ):
        raise HttpError(422, "职能部门招聘须选择所属部门的已建立岗位")
    locations = {p["id"]: p for p in options["work_locations"]}
    reviewers = {p["id"]: p for p in options["reviewers"]}
    if any(pk not in locations for pk in form.work_location_ids) or any(
        pk not in reviewers for pk in data["test_reviewer_ids"]
    ):
        raise HttpError(422, "工作地点或测试题审核人已失效，请重新选择")
    person = Person.objects.get(pk=options["applicant_id"])
    reviewer_employee_numbers = dict(
        Person.objects.filter(pk__in=data["test_reviewer_ids"]).values_list("pk", "employee_no")
    )
    return dict(
        form=data,
        applicant={
            "id": person.pk,
            "user_id": actor.pk,
            "name": person.name,
            "employee_no": person.employee_no or "",
        },
        department={"id": options["department_id"], "name": options["department_name"]},
        position={"id": position["id"], "name": position["name"]},
        ownership=owner,
        work_locations=[locations[pk] for pk in dict.fromkeys(form.work_location_ids)],
        test_reviewers=[
            {**reviewers[pk], "employee_no": reviewer_employee_numbers[pk] or ""}
            for pk in dict.fromkeys(data["test_reviewer_ids"])
        ],
        experience_sources=[
            {"index": index, "text": text}
            for index, text in enumerate(EXPERIENCE_OPTION_SOURCES)
            if text in data["experience"]
        ],
        submitted_at=at.isoformat(),
    )


def _capability_base(actor, project_submit=None):
    return {
        "can_submit": _can_submit(actor) if project_submit is None else project_submit,
        "can_review": _manager(actor, "review_recruitment_request"),
        "can_assign": _manager(actor, "assign_recruitment_request"),
        "retry_scope": _scope(actor, "retry_recruitment_request"),
    }


def _capabilities(actor, row=None, *, base=None, ending=False):
    base = base or _capability_base(actor)
    can_submit = base["can_submit"]
    manager_review = base["can_review"]
    manager_assign = base["can_assign"]
    status = "ENDED" if ending else (row.status if row else None)
    return dict(
        can_submit=can_submit,
        can_review=manager_review and (row is None or status == "PENDING_REVIEW"),
        can_assign=manager_assign and (row is None or status == "PENDING_ASSIGNMENT"),
        can_resubmit=bool(
            row and row.applicant_id == actor.pk and status == "REJECTED" and can_submit
        ),
        can_reassign=bool(row and status == "ACTIVE" and manager_assign),
        can_retry=bool(
            row
            and _scope_allows_applicant(base["retry_scope"], actor.pk, row.applicant_id)
            and (status != "ENDED" or row.external_record_id)
            and any(
                job.status == "FAILED"
                and not (ending and job.operation == "CREATE" and not job.record_id)
                for job in row.deliveries.all()
            )
        ),
    )


def _visible(actor, *, submitting_project_id=None):
    from modules.annotation.services import member_project_ids

    scope = _scope(actor, "view_recruitment_requests")
    rows = RecruitmentRequest.objects.all()
    if active_person_id(actor) is None:
        return rows.none()
    independent = _visible_scope(rows, actor, scope, recruitment_manager_eligible(actor))
    member_ids = member_project_ids(actor, "recruitment")
    if submitting_project_id is not None:
        member_ids = member_ids | {submitting_project_id}
    return (
        independent | rows.filter(applicant=actor, project_id__in=member_ids)
        if member_ids
        else independent
    )


def _read_context(actor, project_id):
    if project_id is None:
        return _visible(actor), None
    project, _, allowed, _ = _application_context(actor, project_id, None)
    if not allowed:
        _require_project_context(actor, project_id)
    rows = _visible(actor, submitting_project_id=project.pk if allowed else None)
    return rows.filter(project=project), allowed


def _get(actor, request_id, lock=False, *, rows=None):
    if lock:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [78291, request_id])
    query = _visible(actor) if rows is None else rows
    return get_object_or_404(query.select_for_update() if lock else query, pk=request_id)


def _result(actor, row, *, capabilities=None, ending=False):
    snapshot = row.snapshot
    return dict(
        id=row.pk,
        version=row.version,
        status=row.status,
        source=row.source,
        trial_id=row.trial_id,
        applicant_id=row.applicant_id,
        applicant_name=snapshot.get("applicant", {}).get("name", ""),
        department_name=snapshot.get("department", {}).get("name", ""),
        ownership_name=snapshot.get("ownership", {}).get("name", ""),
        position_name=snapshot.get("position", {}).get("name", ""),
        headcount=row.headcount,
        deadline=row.deadline,
        submitted_at=row.submitted_at,
        latest_submitted_at=row.latest_submitted_at,
        form=snapshot["form"],
        snapshot=snapshot,
        rejection_reason=row.rejection_reason,
        hr_person_id=row.hr_person_id,
        hr_name=row.hr_snapshot.get("name", ""),
        assignment_version=row.assignment_version,
        ended_at=row.ended_at,
        end_reason=row.end_reason,
        external_record_id=row.external_record_id or "",
        external_number=row.external_number,
        capabilities=_capabilities(actor, row, base=capabilities, ending=ending),
        events=[
            {
                "id": event.pk,
                "action": event.action,
                "actor_id": event.actor_id,
                "actor_name": event.details.get("actor_name", "姓名未维护")
                if event.actor_id
                else "系统",
                "version": event.version,
                "details": event.details,
                "created_at": event.created_at,
            }
            for event in sorted(row.events.all(), key=lambda event: event.pk)
        ],
        deliveries=[
            {
                key: getattr(job, key)
                for key in (
                    "id",
                    "operation",
                    "status",
                    "version",
                    "round",
                    "assignment_version",
                    "error_code",
                    "error_message",
                    "record_id",
                    "external_comment_id",
                )
            }
            for job in sorted(row.deliveries.all(), key=lambda job: (job.event_seq, job.pk))
        ],
        revisions=[
            {
                "version": revision.version,
                "snapshot": revision.snapshot,
                "submitted_at": revision.submitted_at,
                "submitted_by_id": revision.submitted_by_id,
            }
            for revision in sorted(row.revisions.all(), key=lambda revision: revision.version)
        ],
    )


@contextmanager
def _recruitment_read_snapshot():
    # 计划和幂等回执可能已在事务内；独立查询自行取得一致的只读快照。
    if connection.in_atomic_block:
        yield
        return
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield


def read_recruitment_assignment_receipt(actor, snapshot):
    """批次回执含办理时的提报详情，只能回放当前仍可见的整批结果。"""
    ids = {item["id"] for item in snapshot["results"] if item.get("request") is not None}
    if ids != set(_visible(actor).filter(pk__in=ids).values_list("pk", flat=True)):
        raise Http404
    return snapshot


def read_recruitment_request_detail(actor, request_id, *, project_id=None):
    with _recruitment_read_snapshot():
        rows, project_submit = _read_context(actor, project_id)
        row = _get(actor, request_id, rows=rows)
        ending = row.status != "ENDED" and bool(recruitment_end_reason(row))
        return _result(
            actor, row, ending=ending, capabilities=_capability_base(actor, project_submit)
        )


@transaction.atomic
def recruitment_request_detail(actor, request_id, *, project_id=None):
    rows, project_submit = _read_context(actor, project_id)
    row = _get(actor, request_id, lock=True, rows=rows)
    return _result(
        actor, end_recruitment_request(row), capabilities=_capability_base(actor, project_submit)
    )


def _visible_page_rows(actor, project_id, offset, limit):
    if offset < 0 or limit < 1 or limit > 100:
        raise HttpError(422, "分页范围无效")
    return _read_context(actor, project_id)


def read_recruitment_requests_page(actor, *, project_id=None, offset=0, limit=50, **filters):
    with _recruitment_read_snapshot():
        rows, project_submit = _visible_page_rows(actor, project_id, offset, limit)
        return _page_result(
            actor,
            rows,
            offset=offset,
            limit=limit,
            check_end_conditions=True,
            project_submit=project_submit,
            **filters,
        )


@transaction.atomic
def recruitment_requests_page(actor, *, project_id=None, offset=0, limit=50, **filters):
    rows, project_submit = _visible_page_rows(actor, project_id, offset, limit)
    today = timezone.now().astimezone(SHANGHAI).date()
    non_ended = rows.exclude(status="ENDED")
    candidate_project_ids = set(
        non_ended.filter(project_id__isnull=False).values_list("project_id", flat=True)
    )
    end_project_ids = _trial_failed_project_ids(candidate_project_ids) | _completed_project_ids(
        candidate_project_ids
    )
    for row in non_ended.filter(
        Q(deadline__lt=today)
        | Q(project_id__in=end_project_ids)
        | Q(trial__status="FAILED")
        | Q(trial__failure_flow="", trial__result="FAILURE")
        | Q(trial__failure_flow="", trial__status="RETROSPECTIVE")
    ).distinct():
        end_recruitment_request(row)
    return _page_result(
        actor, rows, offset=offset, limit=limit, project_submit=project_submit, **filters
    )


def _page_result(
    actor,
    rows,
    *,
    offset,
    limit,
    check_end_conditions=False,
    project_submit=None,
    status="",
    delivery_status="",
    search="",
    hr_person_id=None,
    submitted_from=None,
    submitted_to=None,
):
    if status:
        rows = rows.filter(status=status)
    if delivery_status:
        latest_status = Subquery(
            RecruitmentDelivery.objects.filter(request_id=OuterRef("pk"))
            .order_by("-event_seq", "-pk")
            .values("status")[:1]
        )
        if delivery_status in ("WAITING", "PENDING"):
            rows = rows.annotate(_latest_delivery_status=latest_status).filter(
                Q(_latest_delivery_status__isnull=True) | Q(_latest_delivery_status="PENDING")
            )
        elif delivery_status == "FAILED":
            rows = rows.filter(deliveries__status="FAILED").distinct()
        else:
            rows = rows.annotate(_latest_delivery_status=latest_status).filter(
                _latest_delivery_status=delivery_status
            )
    if hr_person_id is not None:
        rows = rows.filter(hr_person_id=hr_person_id)
    if submitted_from:
        rows = rows.filter(submitted_at__date__gte=submitted_from)
    if submitted_to:
        rows = rows.filter(submitted_at__date__lte=submitted_to)
    if search:
        query = (
            Q(snapshot__position__name__icontains=search)
            | Q(snapshot__ownership__name__icontains=search)
            | Q(snapshot__applicant__name__icontains=search)
        )
        normalized_id = search.strip().lstrip("#").strip()
        if normalized_id.isdigit():
            parsed_id = int(normalized_id)
            if 1 <= parsed_id <= 2_147_483_647:
                query |= Q(pk=parsed_id)
        rows = rows.filter(query)
    base = _capability_base(actor, project_submit)
    total = rows.count()
    page = list(
        rows.prefetch_related("events", "deliveries", "revisions").order_by("-submitted_at", "-pk")[
            offset : offset + limit
        ]
    )
    endings = (
        _end_reasons([row for row in page if row.status != "ENDED"]) if check_end_conditions else {}
    )
    return dict(
        total=total,
        items=[_result(actor, row, capabilities=base, ending=row.pk in endings) for row in page],
    )


def _open_task(row):
    approval.open_business_task(
        approval_type="RECRUITMENT_REQUEST",
        object_type="recruitment_request",
        object_id=row.pk,
        initiator_id=row.applicant_id,
        round=row.version,
        snapshot={
            "project_name": "招聘提报 · " + row.snapshot["position"]["name"],
            "project_id": row.project_id,
            "recruitment_request_id": row.pk,
            "version": row.version,
        },
    )


def _revision(row, actor, key, fingerprint):
    RecruitmentRequestRevision.objects.create(
        request=row,
        version=row.version,
        snapshot=row.snapshot,
        submitted_by=actor,
        idempotency_key=key,
        request_hash=fingerprint,
        submitted_at=row.latest_submitted_at,
    )


def _next_event_seq(row):
    last = row.deliveries.order_by("-event_seq").values_list("event_seq", flat=True).first()
    return (last or 0) + 1


def _create_delivery(row, *, operation, payload=None, hr_snapshot=None):
    job = RecruitmentDelivery.objects.create(
        request=row,
        version=row.version,
        round=row.version,
        assignment_version=row.assignment_version,
        event_seq=_next_event_seq(row),
        operation=operation,
        payload=payload or {},
        hr_snapshot=hr_snapshot or {},
        record_id=row.external_record_id or "",
    )
    transaction.on_commit(lambda job_id=job.pk: _schedule(job_id))
    return job


@transaction.atomic
def submit_recruitment_request(actor, command):
    command = RecruitmentSubmit.model_validate(command)
    _lock_submission_projects(actor, command)
    if active_person_id(actor) is None:
        raise PermissionDenied
    fingerprint = _hash(
        command.model_dump(exclude={"idempotency_key", "context_project_id", "context_trial_id"})
    )
    _lock(f"recruitment-submit:{actor.pk}:{command.idempotency_key}")
    previous = RecruitmentRequest.objects.filter(
        applicant=actor, idempotency_key=command.idempotency_key
    ).first()
    command, allowed = _submission_context(actor, command, replay=previous)
    if previous:
        if previous.request_hash != fingerprint:
            raise HttpError(409, "提交请求标识已用于其他内容")
        return _result(
            actor, end_recruitment_request(previous), capabilities=_capability_base(actor, allowed)
        )
    now = timezone.now()
    snapshot = _snapshot(
        actor,
        command.form,
        now,
        project_id=command.context_project_id,
        trial_id=command.context_trial_id,
    )
    row = RecruitmentRequest.objects.create(
        applicant=actor,
        applicant_person_id=snapshot["applicant"]["id"],
        department_id=command.form.department_id,
        position_id=command.form.position_id,
        project_id=command.form.ownership_id if command.form.ownership_type == "PROJECT" else None,
        trial_id=command.context_trial_id,
        ownership_type=command.form.ownership_type,
        ownership_id=command.form.ownership_id,
        source=command.source,
        snapshot=snapshot,
        headcount=command.form.headcount,
        deadline=command.form.deadline,
        idempotency_key=command.idempotency_key,
        request_hash=fingerprint,
        submitted_at=now,
        latest_submitted_at=now,
    )
    _revision(row, actor, command.idempotency_key, fingerprint)
    _open_task(row)
    job = _create_delivery(row, operation="CREATE")
    _event(row, "SUBMITTED", actor, command.idempotency_key, delivery_id=job.pk)
    return _result(actor, row, capabilities=_capability_base(actor, True))


@transaction.atomic
def resubmit_recruitment_request(actor, request_id, command):
    command = RecruitmentResubmit.model_validate(command)
    _lock_submission_projects(actor, command, request_id=request_id)
    if active_person_id(actor) is None:
        raise PermissionDenied
    rows = RecruitmentRequest.objects.filter(applicant=actor)
    row = _get(actor, request_id, lock=True, rows=rows)
    fingerprint = _hash(
        command.model_dump(exclude={"idempotency_key", "context_project_id", "context_trial_id"})
    )
    previous = row.revisions.filter(idempotency_key=command.idempotency_key).first()
    command, allowed = _submission_context(
        actor, command, resubmit=True, replay=row if previous else None
    )
    if command.context_project_id is not None and command.context_project_id != row.project_id:
        raise HttpError(422, "招聘提报必须归属当前项目")
    if previous:
        if previous.request_hash != fingerprint:
            raise HttpError(409, "重提请求标识已用于其他内容")
        return _result(
            actor, end_recruitment_request(row), capabilities=_capability_base(actor, allowed)
        )
    row = end_recruitment_request(row)
    if row.status == "ENDED":
        return _result(actor, row)
    if row.status != "REJECTED" or row.version != command.version:
        raise HttpError(409, "提报状态或版本已变化，请刷新")
    now = timezone.now()
    row.snapshot = _snapshot(
        actor,
        command.form,
        now,
        project_id=command.context_project_id,
        trial_id=command.context_trial_id,
    )
    row.snapshot["submitted_at"] = row.submitted_at.isoformat()
    row.version += 1
    row.status = "PENDING_REVIEW"
    row.rejection_reason = ""
    row.department_id = command.form.department_id
    row.position_id = command.form.position_id
    row.ownership_type = command.form.ownership_type
    row.ownership_id = command.form.ownership_id
    new_project_id = command.form.ownership_id if command.form.ownership_type == "PROJECT" else None
    if command.context_trial_id is not None and new_project_id == command.context_project_id:
        row.trial_id = command.context_trial_id
    elif new_project_id != row.project_id:
        row.trial_id = None
    row.project_id = new_project_id
    row.deadline = command.form.deadline
    row.headcount = command.form.headcount
    row.latest_submitted_at = now
    row.save()
    _revision(row, actor, command.idempotency_key, fingerprint)
    _open_task(row)
    has_create = bool(
        row.external_record_id
        or row.deliveries.filter(operation="CREATE").exclude(status="STOPPED").exists()
    )
    job = _create_delivery(row, operation="RESUBMIT" if has_create else "CREATE")
    _event(row, "RESUBMITTED", actor, command.idempotency_key, delivery_id=job.pk)
    return _result(actor, row, capabilities=_capability_base(actor, True))


def _duplicate_event(row, actor, key, action, fingerprint):
    previous = row.events.filter(actor=actor, idempotency_key=key).first()
    if previous and (
        previous.action != action or previous.details.get("request_hash") != fingerprint
    ):
        raise HttpError(409, "操作请求标识已用于其他内容")
    return previous


@transaction.atomic
def review_recruitment_request(actor, request_id, command, *, task_id=None):
    command = RecruitmentReview.model_validate(command)
    _require_manager(actor, "review_recruitment_request")
    row = _get(actor, request_id, lock=True)
    fingerprint = _hash(command.model_dump())
    if _duplicate_event(row, actor, command.idempotency_key, "REVIEWED", fingerprint):
        return _result(actor, end_recruitment_request(row))
    row = end_recruitment_request(row)
    if row.status == "ENDED":
        return _result(actor, row)
    if row.version != command.version or row.status != "PENDING_REVIEW":
        raise HttpError(409, "审批版本或状态已变化，请刷新")
    task = approval.current_business_task(
        approval_type="RECRUITMENT_REQUEST", object_id=row.pk, lock=True
    )
    if task_id is not None and (not task or task.pk != task_id):
        raise HttpError(409, "审批待办已变化，请刷新")
    reason = command.reason.strip()
    if command.decision == "REJECTED" and not reason:
        raise HttpError(422, "驳回原因不能为空")
    row.status = "PENDING_ASSIGNMENT" if command.decision == "APPROVED" else "REJECTED"
    row.rejection_reason = reason if command.decision == "REJECTED" else ""
    row.save(update_fields=["status", "rejection_reason", "updated_at"])
    now = timezone.now()
    approval.record_business_review(
        approval_type="RECRUITMENT_REQUEST",
        object_type="recruitment_request",
        object_id=row.pk,
        actor_id=actor.pk,
        decision=command.decision,
        reason=reason,
        version=row.version,
        round=row.version,
        decided_at=now,
    )
    approval.finish_business_task(
        approval_type="RECRUITMENT_REQUEST",
        object_id=row.pk,
        actor_id=actor.pk,
        status=command.decision,
        at=now,
    )
    delivery_ids = []
    if (
        row.external_record_id
        or row.deliveries.filter(operation="CREATE").exclude(status="STOPPED").exists()
    ):
        if command.decision == "APPROVED":
            delivery_ids.append(_create_delivery(row, operation="APPROVE").pk)
        else:
            delivery_ids.append(_create_delivery(row, operation="REJECT_FIELD").pk)
            delivery_ids.append(
                _create_delivery(
                    row,
                    operation="REJECT_COMMENT",
                    payload={"reason": reason, "round": row.version},
                ).pk
            )
    _event(
        row,
        "REVIEWED",
        actor,
        command.idempotency_key,
        decision=command.decision,
        reason=reason,
        request_hash=fingerprint,
        delivery_ids=delivery_ids,
    )
    return _result(actor, row)


def _schedule(job_id):
    from .recruitment_delivery import schedule_recruitment_delivery

    schedule_recruitment_delivery(job_id)


def _assign(row, actor, hr, *, reason="", key=None, fingerprint=None):
    before = row.hr_snapshot
    row.hr_person = hr
    row.hr_snapshot = {"id": hr.pk, "name": hr.name, "employee_no": hr.employee_no or ""}
    row.assignment_version += 1
    row.assigned_at = timezone.now()
    row.status = "ACTIVE"
    row.save(
        update_fields=[
            "hr_person",
            "hr_snapshot",
            "assignment_version",
            "assigned_at",
            "status",
            "updated_at",
        ]
    )
    if before:
        operation = "REASSIGN"
    elif (
        row.external_record_id
        or row.deliveries.filter(operation="CREATE").exclude(status="STOPPED").exists()
    ):
        operation = "ASSIGN"
    else:
        operation = "CREATE"
    job = _create_delivery(row, operation=operation, hr_snapshot=row.hr_snapshot)
    _event(
        row,
        "REASSIGNED" if before else "ASSIGNED",
        actor,
        key,
        before=before,
        after=row.hr_snapshot,
        reason=reason,
        assignment_version=row.assignment_version,
        request_hash=fingerprint or "",
        delivery_id=job.pk,
    )


def _actor_company_id(actor):
    person_id = active_person_id(actor)
    if not person_id:
        return None
    return _current_assignments(person_id).values_list("company_id", flat=True).first()


@transaction.atomic
def assign_recruitment_requests(actor, command):
    command = RecruitmentAssign.model_validate(command)
    _require_manager(actor, "assign_recruitment_request")
    fingerprint = _hash(command.model_dump())
    _lock(f"recruitment-batch:{actor.pk}:{command.idempotency_key}")
    batch = RecruitmentAssignmentBatch.objects.filter(
        actor=actor, idempotency_key=command.idempotency_key
    ).first()
    if batch:
        if batch.request_hash != fingerprint:
            raise HttpError(409, "分配批次标识已用于其他内容")
        return {"batch_id": batch.pk, "results": batch.results}
    hr = _hr_people(company_id=_actor_company_id(actor)).filter(pk=command.hr_person_id).first()
    if not hr:
        raise HttpError(422, "所选对接HR须属于人才开发部且在职并已启用MMOS账号")
    results = []
    # All overlapping batches acquire request locks in the same global order.
    for item in sorted(command.items, key=lambda item: item.id):
        try:
            with transaction.atomic():
                row = end_recruitment_request(_get(actor, item.id, lock=True))
                if row.version != item.version or row.status != "PENDING_ASSIGNMENT":
                    results.append(
                        dict(
                            id=item.id,
                            success=False,
                            error="版本或状态已变化，需求须为有效待分配状态",
                            request=None,
                        )
                    )
                    continue
                _assign(row, actor, hr)
                results.append(
                    dict(id=item.id, success=True, error="", request=_result(actor, row))
                )
        except (HttpError, PermissionDenied) as error:
            results.append(dict(id=item.id, success=False, error=str(error), request=None))
        except Http404:
            results.append(
                dict(id=item.id, success=False, error="需求不存在或无权访问", request=None)
            )
    # Persist JSON-compatible response for exact retries even after later state changes.
    from ..recruitment_schemas import RecruitmentAssignmentResult

    saved = [
        RecruitmentAssignmentResult.model_validate(result).model_dump(mode="json")
        for result in results
    ]
    batch = RecruitmentAssignmentBatch.objects.create(
        actor=actor,
        idempotency_key=command.idempotency_key,
        request_hash=fingerprint,
        results=saved,
    )
    return dict(batch_id=batch.pk, results=saved)


@transaction.atomic
def reassign_recruitment_request(actor, request_id, command):
    command = RecruitmentReassign.model_validate(command)
    _require_manager(actor, "assign_recruitment_request")
    row = _get(actor, request_id, lock=True)
    fingerprint = _hash(command.model_dump())
    if _duplicate_event(row, actor, command.idempotency_key, "REASSIGNED", fingerprint):
        return _result(actor, end_recruitment_request(row))
    row = end_recruitment_request(row)
    if row.status == "ENDED":
        return _result(actor, row)
    if (
        row.version != command.version
        or row.assignment_version != command.assignment_version
        or row.status != "ACTIVE"
    ):
        raise HttpError(409, "仅可调整有效进行中需求的对接HR")
    hr = _hr_people(company_id=_actor_company_id(actor)).filter(pk=command.hr_person_id).first()
    if not hr:
        raise HttpError(422, "所选对接HR须属于人才开发部且在职并已启用MMOS账号")
    if row.hr_person_id == hr.pk:
        raise HttpError(422, "该需求当前已分配给所选 HR，无需重复改派")
    _assign(
        row,
        actor,
        hr,
        reason=command.reason.strip(),
        key=command.idempotency_key,
        fingerprint=fingerprint,
    )
    return _result(actor, row)


@transaction.atomic
def retry_recruitment_request(actor, request_id, *, delivery_id=None):
    row = end_recruitment_request(_get(actor, request_id, lock=True))
    scope = _scope(actor, "retry_recruitment_request")
    if not _scope_allows_applicant(scope, actor.pk, row.applicant_id):
        raise PermissionDenied
    if row.status == "ENDED" and not row.external_record_id:
        return _result(actor, row)
    failed = row.deliveries.filter(status="FAILED")
    if delivery_id is not None:
        job = failed.filter(pk=delivery_id).first()
    else:
        job = failed.order_by("event_seq", "pk").first()
    if not job:
        raise HttpError(409, "当前没有允许重试的失败回写，同步结果未确认时已暂停重试")
    if row.status == "ENDED" and not (job.record_id or row.external_record_id):
        return _result(actor, row)
    job.status = "PENDING"
    job.error_code = ""
    job.error_message = ""
    job.save(update_fields=["status", "error_code", "error_message", "updated_at"])
    _event(row, "RETRY", actor, delivery_id=job.pk, operation=job.operation)
    transaction.on_commit(lambda job_id=job.pk: _schedule(job_id))
    return _result(actor, row)


def recruitment_task_scope(actor, *, tab, authorization=None):
    if authorization is not None:
        eligible = authorization.get("recruitment_manager_eligible")
        if eligible is None:
            eligible = recruitment_manager_eligible(actor)
        if tab == "PENDING":
            can_review = (
                authorization["scopes"].get("hr.review_recruitment_request") == "all" and eligible
            )
            if not can_review:
                return RecruitmentRequest.objects.none().values("pk")
        scope = authorization["scopes"].get("hr.view_recruitment_requests", "none")
        rows = RecruitmentRequest.objects.all()
        independent = (
            RecruitmentRequest.objects.none()
            if scope == "none"
            else _visible_scope(rows, actor, scope, eligible)
        )
        if scope not in {"self", "all"}:
            from modules.annotation.services import member_project_ids

            member_ids = member_project_ids(actor, "recruitment")
            if member_ids:
                independent = independent | rows.filter(applicant=actor, project_id__in=member_ids)
        rows = independent
    else:
        if tab == "PENDING" and not _manager(actor, "review_recruitment_request"):
            return RecruitmentRequest.objects.none().values("pk")
        rows = _visible(actor)
    if tab == "PENDING":
        rows = rows.filter(status="PENDING_REVIEW")
    elif tab == "INITIATED":
        rows = rows.filter(applicant=actor)
    return rows.values("pk")
