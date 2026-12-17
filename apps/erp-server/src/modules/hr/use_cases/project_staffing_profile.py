"""项目侧用人只读白名单画像投影；严禁透出隐私字段、证照、紧急联系、银行、薪资或非学历附件。"""

import re

from django.core.files.storage import default_storage
from django.http import Http404
from django.views.decorators.debug import sensitive_variables

from ..material_intake_form import effective_material_fields
from ..models import Person
from .monthly_cost_labels import current_monthly_cost_labels
from .onboarding_access import material_attachment_exists, submitted_material_attachment_path
from .people_queries import _on_duty_days, _onboarding_contract_statuses, _personnel_stage
from .person_dossier import _verified_intake, _verified_intakes
from .personal_information import (
    approved_personal_information,
    approved_personal_information_by_person,
)

_ALLOWED_DOSSIER_KEYS = (
    "gender",
    "education",
    "school",
    "institution_tier",
    "major",
    "major_type",
    "graduation",
    "english",
    "ability_tags",
    "resume_supplement",
)
INTAKE_EDUCATION_ATTACHMENT_KEY = "intake_education_file"
_ABILITY_TAG_SPLIT_RE = re.compile(r"[,，;；、\n\r]+")


def _clean_text(value) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def split_ability_tags(value: str | None) -> list[str]:
    cleaned = _clean_text(value)
    if not cleaned:
        return []
    return list(
        dict.fromkeys(
            token for part in _ABILITY_TAG_SPLIT_RE.split(cleaned) if (token := part.strip())
        )
    )


def _intake_education_attachment(intake) -> dict | None:
    if intake is None or not material_attachment_exists(intake, "education_file"):
        return None
    path = submitted_material_attachment_path(intake, "education_file")
    if path is None or "." not in path:
        return None
    ext = path.rsplit(".", 1)[1]
    return {
        "attachment_key": INTAKE_EDUCATION_ATTACHMENT_KEY,
        "name": f"学历证明附件.{ext}",
        "state": None,
        "observed_at": intake.submitted_at,
        "current_source_available": True,
    }


@sensitive_variables()
def project_person_staffing_profile(person_id: int) -> dict | None:
    """为项目侧返回已脱敏的人员用人画像。

    调用方（annotation 模块）必须先完成项目查看权与项目成员归属校验；本函数只返回
    非隐私用人白名单字段与学历证明附件清单，不暴露任何其他 HR 敏感档案或附件。
    """
    from modules.integration import services as integration_services

    person = (
        Person.objects.select_related("organization", "position", "work_location_ref", "manager")
        .filter(pk=person_id)
        .first()
    )
    if person is None:
        return None

    _, intake = _verified_intake(person.pk)
    changes, _, _ = approved_personal_information(person.pk)
    local_fields = {**(effective_material_fields(intake) if intake else {}), **changes}
    source_fields = integration_services.personnel_project_profile_fields(person.pk)

    merged = {
        key: _clean_text(local_fields.get(key)) or _clean_text(source_fields.get(key))
        for key in _ALLOWED_DOSSIER_KEYS
    }
    cost_label = current_monthly_cost_labels({person.pk})[person.pk]
    special_plans = (
        [plan.strip() for plan in person.special_plans if isinstance(plan, str) and plan.strip()]
        if isinstance(person.special_plans, list)
        else []
    )
    education_attachments: list[dict] = []
    if intake_file := _intake_education_attachment(intake):
        education_attachments.append(intake_file)
    education_attachments.extend(
        integration_services.personnel_project_education_attachments(person.pk)
    )
    return {
        "person_id": person.pk,
        "employee_no": person.employee_no,
        "name": person.name,
        "employment_status": person.employment_status,
        "department_name": person.organization.organization_name if person.organization else None,
        "position_name": person.position.position_name if person.position else None,
        "work_location_name": person.work_location_ref.name if person.work_location_ref else None,
        "manager_name": person.manager.name if person.manager else None,
        "gender": merged["gender"],
        "work_email": _clean_text(source_fields.get("work_email")),
        "company_feishu_account": _clean_text(source_fields.get("company_feishu_account")),
        "company_feishu_account_conflict": bool(
            source_fields.get("company_feishu_account_conflict")
        ),
        "employment_type": _clean_text(person.employment_type),
        "personnel_stage": _personnel_stage(person),
        "job_level": _clean_text(person.job_level),
        "hire_date": person.hire_date or person.probation_start_date,
        "on_duty_days": _on_duty_days([person]).get(person.pk),
        "onboarding_contract_status": _onboarding_contract_statuses([person]).get(person.pk),
        "special_plans": special_plans,
        "monthly_cost_label": {
            "month": cost_label["month"],
            "label": cost_label["label"],
            "pending": cost_label["pending"],
        },
        "background": {
            "education": merged["education"],
            "institution_tier": merged["institution_tier"],
            "school": merged["school"],
            "major": merged["major"],
            "major_type": merged["major_type"],
            "graduation": merged["graduation"],
            "english": merged["english"],
            "ability_tags": merged["ability_tags"],
            "work_experience_summary": _clean_text(person.work_experience_summary),
            "resume_supplement": merged["resume_supplement"],
            "education_attachments": education_attachments,
        },
    }


@sensitive_variables()
def download_project_person_education_attachment(person_id: int, attachment_key: str) -> dict:
    """下载项目侧允许查看的员工学历证明附件（仅限学历证明白名单，不含证照/银行卡/简历）。"""
    from modules.integration import services as integration_services

    if attachment_key == INTAKE_EDUCATION_ATTACHMENT_KEY:
        _, intake = _verified_intake(person_id)
        path = submitted_material_attachment_path(intake, "education_file") if intake else None
        if path is None or "." not in path:
            raise Http404
        try:
            with default_storage.open(path, "rb") as stream:
                content = stream.read()
        except FileNotFoundError:
            raise Http404 from None
        ext = path.rsplit(".", 1)[1]
        return {"content": content, "name": f"学历证明附件.{ext}"}
    return integration_services.download_personnel_project_education_attachment(
        person_id, attachment_key
    )


@sensitive_variables()
def project_people_staffing_backgrounds(person_ids) -> dict[int, dict]:
    """批量返回项目调配侧脱敏白名单背景字段（仅限学历、专业、能力标签，严禁透出隐私或附件）。

    调用方必须先完成人员调配项目查看范围校验；本函数采用与 project_person_staffing_profile
    完全同源的合并口径：优先读取已核验入职资料/已审批个人信息变更，缺失时回退已核实飞书人员主库快照。
    """
    from modules.integration import services as integration_services

    ids = {pid for pid in person_ids if type(pid) is int and pid > 0}
    if not ids:
        return {}
    intakes = _verified_intakes(ids)
    changes_map = approved_personal_information_by_person(ids)
    sources_map = integration_services.personnel_project_profile_fields_by_person(ids)
    result: dict[int, dict] = {}
    for pid in ids:
        intake = intakes.get(pid)
        changes = changes_map.get(pid, {})
        local_fields = {**(effective_material_fields(intake) if intake else {}), **changes}
        source_fields = sources_map.get(pid, {})
        education = _clean_text(local_fields.get("education")) or _clean_text(
            source_fields.get("education")
        )
        major = _clean_text(local_fields.get("major")) or _clean_text(source_fields.get("major"))
        raw_tags = _clean_text(local_fields.get("ability_tags")) or _clean_text(
            source_fields.get("ability_tags")
        )
        result[pid] = {
            "education": education,
            "major": major,
            "ability_tags": split_ability_tags(raw_tags),
        }
    return result
