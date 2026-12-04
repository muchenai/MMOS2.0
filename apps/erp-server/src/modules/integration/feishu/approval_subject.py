"""每类审批的员工来源显式配置；该解析结果本身不授予 HR 写权限。"""

import re
from dataclasses import dataclass, field

from .approval_client import ApprovalInstanceDetail
from .approval_field_mapping import MAPPINGS


class ApprovalSubjectError(ValueError):
    def __init__(self, code="approval_subject_invalid"):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ApprovalSubject:
    open_id: str = field(repr=False)
    user_id: str | None = field(repr=False)
    source: str
    widget_id: str = ""


def _open_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"ou_[a-zA-Z0-9_-]{1,125}", value):
        raise ApprovalSubjectError()
    return value


def resolve_approval_subject(
    detail: ApprovalInstanceDetail, *, resolve_user_id=None
) -> ApprovalSubject:
    if not isinstance(detail, ApprovalInstanceDetail) or not detail.actionable:
        raise ApprovalSubjectError("approval_not_approved")
    mapping = next((m for m in MAPPINGS.values() if m.approval_code == detail.approval_code), None)
    if mapping is None or mapping.subject_policy == "UNCONFIGURED":
        raise ApprovalSubjectError("approval_subject_mapping_required")
    if mapping.subject_policy == "SELF_APPLICANT":
        # 只在离职定义明确采用此策略；不作为其他审批缺字段时的兜底。
        return ApprovalSubject(_open_id(detail.initiator_open_id), None, "SELF_APPLICANT")
    candidates = [c for c in detail.controls if c.get("id") == mapping.subject_widget_id]
    if len(candidates) != 1 or candidates[0].get("type") != "contact":
        raise ApprovalSubjectError()
    control = candidates[0]
    open_ids, user_ids = control.get("open_ids"), control.get("value", [])
    if not isinstance(user_ids, list) or len(user_ids) > 1:
        raise ApprovalSubjectError()
    user_id = user_ids[0] if user_ids else None
    if user_id is not None and (
        not isinstance(user_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", user_id)
    ):
        raise ApprovalSubjectError()
    if isinstance(open_ids, list) and len(open_ids) == 1:
        return ApprovalSubject(
            _open_id(open_ids[0]), user_id, "FORM_CONTACT", mapping.subject_widget_id
        )
    if (
        (open_ids is None or open_ids == [])
        and user_id is not None
        and not re.fullmatch(r"\d{17,}", user_id)
        and resolve_user_id is not None
    ):
        resolved_open_id = resolve_user_id(user_id)
        return ApprovalSubject(
            _open_id(resolved_open_id), user_id, "FORM_CONTACT", mapping.subject_widget_id
        )
    raise ApprovalSubjectError()
