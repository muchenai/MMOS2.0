"""受控历史补录，由人事核验原始档案并确认，保留证据引用与真实日期。"""

import hashlib
import json

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.models import BusinessOperation
from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.integration.use_cases import historical_person_source
from modules.organization.models import Organization, Position
from modules.organization.services import lock_structure_mutation, position_is_selectable

from ..models import Person
from .assignment_validation import target_resources
from .assignment_write import replace_assignment
from .people import save_person

SALT = "hr.historical_person"
OBJECT = "historical_person_import"
ACTION = "person.historical_imported"


def _authorize(actor, department_id):
    if not iam.business_permissions_enabled():
        raise PermissionDenied
    context = iam.business_authorization_summary(actor, granular=True)
    read = context["read_scopes"].get("hr.view_people")
    assign = context["object_scopes"].get("hr.change_primary_assignment")
    if (
        context["scopes"]["hr.create_person"] != "all"
        or not read
        or not read.allow_all
        or read.deny_all
        or read.deny_departments
        or read.deny_people
        or not assign
        or not assign.department_allowed(department_id)
    ):
        raise PermissionDenied


def historical_person_source_ready():
    """仅当飞书人员主库（108项映射）及人事飞书应用凭据就绪时放行历史补录。"""
    return historical_person_source.historical_person_source_configured()


def _require_verified_history():
    if not historical_person_source_ready():
        raise HttpError(409, "历史来源尚未接通，只能核对工号，暂不能正式补录")


def _verify_source_evidence(payload):
    _require_verified_history()
    if not historical_person_source.historical_person_source_configured():
        # 允许单测显式 monkeypatch historical_person_source_ready 时独立验证事务与幂等逻辑。
        return None
    evidence = historical_person_source.lookup_historical_person_source(payload.employee_no)
    if evidence.get("status") != "verified":
        raise HttpError(409, evidence.get("issue") or "历史来源核验未通过，暂不能补录")
    if (
        payload.source_reference != evidence.get("source_reference")
        or payload.account_evidence_reference != evidence.get("account_evidence_reference")
    ):
        raise HttpError(409, "历史来源编号或企业账号核对编号与飞书核验结果不一致，请重新核对")
    if evidence.get("name") and payload.name.strip() != evidence["name"].strip():
        raise HttpError(409, f"姓名与飞书人员主库记录（{evidence['name']}）不一致，请先核对")
    return evidence


def historical_person_options(actor):
    if not iam.business_permissions_enabled():
        raise PermissionDenied
    context = iam.business_authorization_summary(actor, granular=True)
    read = context["read_scopes"].get("hr.view_people")
    assign = context["object_scopes"].get("hr.change_primary_assignment")
    if (
        context["scopes"]["hr.create_person"] != "all"
        or not read
        or not read.allow_all
        or read.deny_all
        or read.deny_departments
        or read.deny_people
        or not assign
    ):
        raise PermissionDenied

    today = timezone.localdate()
    companies = list(
        Organization.objects.filter(
            organization_type="COMPANY",
            status="ACTIVE",
            parent__isnull=True,
            company__isnull=True,
        ).order_by("organization_id")
    )
    company_ids = {company.pk for company in companies}
    all_depts = {
        dept.pk: dept
        for dept in Organization.objects.filter(
            organization_type="DEPARTMENT",
            company_id__in=company_ids,
        ).order_by("organization_id")
    }

    def _active_department_chain(dept):
        seen = set()
        node = dept
        while node is not None and node.pk not in company_ids:
            if node.pk in seen or node.status != "ACTIVE" or node.parent_id is None:
                return False
            seen.add(node.pk)
            if node.parent_id in company_ids:
                return node.company_id == node.parent_id
            node = all_depts.get(node.parent_id)
        return False

    departments = [
        dept
        for dept in all_depts.values()
        if _active_department_chain(dept) and assign.department_allowed(dept.pk)
    ]
    allowed_dept_ids = {dept.pk for dept in departments}
    positions = [
        pos
        for pos in Position.objects.filter(status="ACTIVE", company_id__in=company_ids).order_by(
            "position_id"
        )
        if pos.department_id is None
        or (pos.department_id in allowed_dept_ids and position_is_selectable(pos, today))
    ]
    return {
        "companies": [{"id": c.pk, "name": c.organization_name} for c in companies],
        "departments": [
            {"id": d.pk, "name": d.organization_name, "company_id": d.company_id}
            for d in departments
        ],
        "positions": [
            {
                "id": p.pk,
                "name": p.position_name,
                "company_id": p.company_id,
                "department_id": p.department_id,
            }
            for p in positions
        ],
    }


def _digest(payload):
    data = payload.model_dump(mode="json", exclude={"preview_token"})
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _resources(payload):
    today = timezone.localdate()
    if not payload.hire_date <= payload.assignment_date <= today:
        raise HttpError(422, "任职生效日期须介于原入职日期和今天之间")
    # 复用正常任职的公司、部门、岗位检查，确认它们今天仍可作为当前任职。
    return target_resources(
        Person(company_id=payload.company_id),
        {
            "company_id": payload.company_id,
            "department_id": payload.department_id,
            "position_id": payload.position_id,
            "manager_id": None,
        },
        business_day=today,
    )[:3]


def _receipt(actor, payload, *, digest=None):
    receipts = BusinessOperation.objects.filter(object_type=OBJECT, action=ACTION)
    person = Person.objects.filter(employee_no__iexact=payload.employee_no).first()
    if person:
        previous = receipts.filter(object_id=person.pk, actor=actor).first()
        if digest and previous and previous.after["request_digest"] == digest:
            if (
                person.company_id != payload.company_id
                or person.organization_id != payload.department_id
            ):
                raise HttpError(409, "人员归属已变更，请到主库核对")
            return {"person_id": person.pk, "assignment_id": previous.after["assignment_id"]}
        raise HttpError(409, "原员工编号已有档案，请到主库核对")
    if receipts.filter(after__source_reference=payload.source_reference).exists():
        raise HttpError(409, "该历史来源记录已用于补录，请先核对")
    return None


@transaction.atomic
def preview_historical_person(actor, payload):
    _authorize(actor, payload.department_id)
    _verify_source_evidence(payload)
    _receipt(actor, payload)
    company, department, position = _resources(payload)
    return {
        "company": company.organization_name,
        "department": department.organization_name,
        "position": position.position_name,
        "preview_token": signing.dumps([actor.pk, _digest(payload)], salt=SALT),
    }


@transaction.atomic
def apply_historical_person(actor, payload):
    lock_structure_mutation()
    _authorize(actor, payload.department_id)
    evidence = _verify_source_evidence(payload)
    digest = _digest(payload)
    try:
        confirmed = signing.loads(payload.preview_token, salt=SALT)
    except signing.BadSignature:
        confirmed = None
    if confirmed != [actor.pk, digest]:
        raise HttpError(409, "预览与当前资料不一致，请重新预览")
    replay = _receipt(actor, payload, digest=digest)
    if replay:
        return replay
    try:
        signing.loads(payload.preview_token, salt=SALT, max_age=300)
    except signing.BadSignature:
        raise HttpError(409, "预览已过期，请重新预览") from None
    company, department, position = _resources(payload)
    person = save_person(actor, {"employee_no": payload.employee_no, "name": payload.name})
    person.company = company
    person.hire_date = payload.hire_date
    person.employment_type = payload.employment_type
    person.employment_status = Person.EmploymentStatus.EMPLOYED
    person.save(
        update_fields=["company", "hire_date", "employment_type", "employment_status", "updated_at"]
    )
    assignment = replace_assignment(
        actor=actor,
        person=person,
        current=None,
        company=company,
        department=department,
        position=position,
        manager=None,
        date=payload.assignment_date,
        reason="已核验的历史人员补录",
    )
    historical_person_source.link_verified_feishu_mapping(person, evidence)
    record_business_operation(
        actor=actor,
        action=ACTION,
        object_type=OBJECT,
        object_id=person.pk,
        after={
            "assignment_id": assignment.pk,
            "assignment_date": payload.assignment_date,
            "hire_date": payload.hire_date,
            "source_reference": payload.source_reference,
            "account_evidence_reference": payload.account_evidence_reference,
            "request_digest": digest,
        },
    )
    return {"person_id": person.pk, "assignment_id": assignment.pk}
