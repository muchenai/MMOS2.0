"""Read-only orchestration with separate evaluator and real subject identities."""

from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.hr.models import Person

from ..diagnosis_schemas import (
    PermissionDiagnosisInput,
    PermissionDiagnosisOptions,
    PermissionDiagnosisOut,
)
from ..models import AuthorizationRevision, UserPersonLink
from .authorization import current_assignment, evaluation_context, explanation
from .business_authorization import business_permissions_enabled
from .diagnosis_authorization import require_permission_diagnosis
from .diagnosis_sources import permission_sources
from .integration_authorization import interactive_login_forbidden


def _check(key, passed, code, label, *, blocking=True):
    return {
        "key": key,
        "layer": "identity",
        "state": "pass" if passed else "fail",
        "reason_code": code,
        "label": label,
        "detail": "",
        "blocking": blocking,
    }


def options(evaluator, *, object_type, search="", offset=0, limit=20):
    from modules.annotation import services as annotation

    evaluator = require_permission_diagnosis(evaluator)
    if (
        object_type not in {"application", "project"}
        or offset < 0
        or not 1 <= limit <= 50
        or len(search) > 200
    ):
        raise HttpError(422, "查询参数不合法")
    data = annotation.permission_diagnosis_options(
        evaluator, object_type=object_type, search=search, offset=offset, limit=limit
    )
    result = PermissionDiagnosisOptions.model_validate(data).model_dump()
    require_permission_diagnosis(evaluator)
    return result


def diagnose(evaluator, data):
    from modules.annotation import services as annotation

    evaluator = require_permission_diagnosis(evaluator)
    data = validated(PermissionDiagnosisInput, data)
    person = get_object_or_404(Person, pk=data["person_id"])
    link = UserPersonLink.objects.select_related("user").filter(person=person).first()
    subject = link.user if link else None
    facts = annotation.permission_diagnosis_facts(
        evaluator,
        subject,
        object_type=data["object_type"],
        object_id=data["object_id"],
        operation=data["operation"],
    )
    now = timezone.now()
    granular = business_permissions_enabled()
    context = evaluation_context(now, person_id=person.pk, include_diagnostic_sources=True)
    info = explanation(person, now, context)
    interactive = bool(subject and not interactive_login_forbidden(subject.pk))
    assignment = current_assignment(person, context)
    checks = [
        _check(
            "subject_link",
            bool(subject),
            "identity.user_linked" if subject else "identity.user_missing",
            "人员关联账号",
        )
    ]
    if subject:
        checks.extend(
            [
                _check(
                    "subject_active",
                    subject.is_active,
                    "identity.user_active" if subject.is_active else "identity.user_inactive",
                    "账号启用",
                ),
                _check(
                    "subject_interactive",
                    interactive,
                    "identity.interactive_subject"
                    if interactive
                    else "identity.integration_subject",
                    "交互用户身份",
                ),
                _check(
                    "subject_access",
                    not info["access_ended"],
                    "identity.access_current"
                    if not info["access_ended"]
                    else "identity.access_ended",
                    "访问期限",
                ),
            ]
        )
    checks.extend(
        [
            _check(
                "subject_login",
                info["login_ready"],
                "identity.login_ready" if info["login_ready"] else "identity.login_not_ready",
                "登录身份完整性",
                blocking=False,
            ),
            _check(
                "subject_assignment",
                bool(assignment),
                "identity.assignment_valid" if assignment else "identity.assignment_invalid",
                "当前任职资格",
                blocking=False,
            ),
        ]
    )
    permissions = permission_sources(
        subject,
        person,
        facts["permission_codes"],
        context=context,
        info=info,
        now=now,
        granular=granular,
        owner=facts["owner_person_id"],
        assigned=facts["assigned"],
    )
    for row in permissions:
        denied = any(
            source["effect"] == "deny"
            and source["state"] == "effective"
            and source["matches_object"] is True
            for source in row["sources"]
        )
        checks.append(
            {
                "key": row["code"],
                "layer": "permission",
                "state": "pass" if row["allowed"] else "fail",
                "reason_code": "permission.allowed"
                if row["allowed"]
                else "permission.explicit_deny"
                if denied
                else "permission.no_matching_grant",
                "label": row["label"],
                "detail": "单项权限说明；操作结论还需按领域规则取范围交集或并集。",
                "blocking": False,
            }
        )
    checks.extend(facts["checks"])
    blocked = not facts["qualified"] or any(
        check["state"] == "fail" and check.get("blocking", True) for check in checks
    )
    pending = facts["pending_checks"] or any(
        check["state"] == "pending" and check.get("blocking", True) for check in checks
    )
    outcome = "blocked" if blocked else "conditional" if pending else "allowed"
    suggestions = []
    if any(check["state"] == "fail" and check["layer"] == "identity" for check in checks):
        suggestions.append("review_person")
    if any(not row["allowed"] for row in permissions):
        suggestions.append("review_authorization")
    if blocked and data["operation"].startswith("application."):
        suggestions.append("review_approval")
    if data["operation"] == "quotation.submit":
        suggestions.append("review_quotation")
    result = PermissionDiagnosisOut.model_validate(
        {
            **data,
            "evaluated_at": now,
            "evaluator_id": evaluator.pk,
            "person_name": person.name,
            "subject_user_id": subject.pk if subject else None,
            "permissions_mode": "GRANULAR" if granular else "LEGACY",
            "authorization_revision": AuthorizationRevision.objects.filter(pk=1)
            .values_list("version", flat=True)
            .first(),
            "object_label": facts["object_label"],
            "object_version": facts["object_version"],
            "outcome": outcome,
            "entry": facts["entry"],
            "submission_mode": facts["submission_mode"],
            "checks": checks,
            "permissions": permissions,
            "versions": facts["versions"],
            "field_access": facts["field_access"],
            "pending_checks": facts["pending_checks"],
            "suggestions": suggestions,
        }
    ).model_dump()
    evaluator = require_permission_diagnosis(evaluator)
    record_business_operation(
        actor=evaluator,
        action="authorization.diagnosed",
        object_type="permission_diagnosis",
        object_id=data["object_id"],
        after={
            "evaluator_id": evaluator.pk,
            "person_id": person.pk,
            "subject_user_id": subject.pk if subject else None,
            "object_type": data["object_type"],
            "object_id": data["object_id"],
            "operation": data["operation"],
            "outcome": outcome,
            "reason_codes": sorted({check["reason_code"] for check in checks}),
        },
    )
    require_permission_diagnosis(evaluator)
    return result
