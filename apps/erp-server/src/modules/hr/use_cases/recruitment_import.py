"""One-time, explicit-identity import. Never replays an external create or invents approvals."""

import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from ..models import Person
from ..models.recruitment_requests import (
    RecruitmentRequest,
    RecruitmentRequestEvent,
    RecruitmentRequestRevision,
)


def validate_import_rows(rows):
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError("迁移文件必须是最多10000条的记录数组")
    seen = set()
    for index, item in enumerate(rows, 1):
        if not isinstance(item, dict):
            raise ValueError(f"第{index}条不是记录对象")
        rid = item.get("record_id", "")
        if not isinstance(rid, str) or not re.fullmatch(r"rec[A-Za-z0-9]+", rid):
            raise ValueError(f"第{index}条缺少有效record_id")
        if rid in seen:
            raise ValueError(f"第{index}条record_id重复")
        seen.add(rid)
        for key in (
            "applicant_user_id",
            "applicant_person_id",
            "department_id",
            "position_id",
            "ownership_id",
        ):
            if type(item.get(key)) is not int or item[key] <= 0:
                raise ValueError(f"第{index}条缺少明确的{key}映射")
        if item.get("ownership_type") not in {"PROJECT", "DEPARTMENT"}:
            raise ValueError(f"第{index}条归属类型错误")
        if item.get("source_status") not in {"待处理", "进行中", "已完成"}:
            raise ValueError(f"第{index}条来源状态无效")
        if item.get("business_status") not in {"ACTIVE", "ENDED"}:
            raise ValueError(f"第{index}条缺少已核对的迁入业务状态（ACTIVE/ENDED）")
        if not isinstance(item.get("migration_note"), str) or not item["migration_note"].strip():
            raise ValueError(f"第{index}条缺少历史状态核对说明")
        if item["source_status"] == "已完成" and item["business_status"] != "ENDED":
            raise ValueError(f"第{index}条已完成的来源记录必须迁入已结束状态")
        try:
            submitted = datetime.fromisoformat(item["submitted_at"])
            if timezone.is_naive(submitted):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise ValueError(f"第{index}条申请时间必须包含时区") from None
    return rows


def _resolved(item):
    from modules.annotation.models import Project
    from modules.iam.models import UserPersonLink
    from modules.organization.models import Organization, Position

    from ..recruitment_schemas import RecruitmentForm

    person = Person.objects.get(pk=item["applicant_person_id"])
    if not UserPersonLink.objects.filter(user_id=item["applicant_user_id"], person=person).exists():
        raise ValueError("申请人账号与人员映射不一致")
    Organization.objects.get(pk=item["department_id"])
    Position.objects.get(pk=item["position_id"])
    if item["ownership_type"] == "PROJECT":
        Project.objects.get(pk=item["ownership_id"])
    else:
        Organization.objects.get(pk=item["ownership_id"])
    if item.get("hr_person_id") is not None:
        Person.objects.get(pk=item["hr_person_id"])
    snapshot = item.get("snapshot")
    if not isinstance(snapshot, dict):
        raise ValueError("缺少来源快照")
    form = RecruitmentForm.model_validate(snapshot.get("form")).model_dump(mode="json")
    for key in ("department_id", "position_id", "ownership_type", "ownership_id"):
        if form[key] != item[key]:
            raise ValueError(f"来源快照{key}与映射不一致")
    for key in ("applicant", "department", "position", "ownership"):
        value = snapshot.get(key)
        if not isinstance(value, dict) or not value.get("name"):
            raise ValueError(f"缺少原始{key}名称快照")
    if snapshot["applicant"].get("id") != person.pk:
        raise ValueError("申请人快照与映射不一致")
    if (
        snapshot["department"].get("id") != item["department_id"]
        or snapshot["position"].get("id") != item["position_id"]
        or snapshot["ownership"].get("id") != item["ownership_id"]
    ):
        raise ValueError("组织或归属快照与映射不一致")
    return snapshot | {"form": form, "submitted_at": item["submitted_at"], "historical": True}


def import_recruitment_history(actor, rows, *, apply=False):
    """Default preflight. Caller supplies reviewed mappings, not name matching heuristics."""
    if not actor.is_active or not actor.is_superuser or actor.is_integration_principal:
        raise PermissionDenied
    rows = validate_import_rows(rows)
    prepared, results = [], []
    for item in rows:
        rid = item["record_id"]
        existing = RecruitmentRequest.objects.filter(external_record_id=rid).first()
        if existing:
            results.append({"record_id": rid, "result": "EXISTS", "id": existing.pk})
            continue
        try:
            prepared.append((item, _resolved(item)))
            results.append({"record_id": rid, "result": "READY"})
        except Exception as exc:
            # Validation messages are local; unexpected exceptions must not expose connection info.
            message = str(exc) if isinstance(exc, ValueError) else "本地对象映射不存在或无效"
            results.append({"record_id": rid, "result": "INVALID", "reason": message[:500]})
    if not apply or any(row["result"] == "INVALID" for row in results):
        return {"applied": False, "items": results}
    with transaction.atomic():
        # One migration at a time. The external ID also has a database unique constraint.
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [78292, 1])
        for item, snapshot in prepared:
            rid = item["record_id"]
            if RecruitmentRequest.objects.filter(external_record_id=rid).exists():
                continue
            form = snapshot["form"]
            deadline = date.fromisoformat(form["deadline"])
            expired = deadline < timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
            ended = item["business_status"] == "ENDED" or expired
            ended_at = (
                datetime.combine(
                    deadline + timedelta(days=1), time(), tzinfo=ZoneInfo("Asia/Shanghai")
                )
                if expired
                else None
            )
            submitted = datetime.fromisoformat(item["submitted_at"])
            fingerprint = hashlib.sha256(
                json.dumps(item, ensure_ascii=False, sort_keys=True).encode()
            ).hexdigest()
            request = RecruitmentRequest.objects.create(
                applicant_id=item["applicant_user_id"],
                applicant_person_id=item["applicant_person_id"],
                department_id=item["department_id"],
                position_id=item["position_id"],
                project_id=item["ownership_id"] if item["ownership_type"] == "PROJECT" else None,
                ownership_type=item["ownership_type"],
                ownership_id=item["ownership_id"],
                source="LEGACY",
                status="ENDED" if ended else "ACTIVE",
                snapshot=snapshot,
                headcount=form["headcount"],
                deadline=deadline,
                idempotency_key=f"legacy:{rid}",
                request_hash=fingerprint,
                hr_person_id=item.get("hr_person_id"),
                hr_snapshot=item.get("hr_snapshot", {}),
                external_record_id=rid,
                external_number=item.get("external_number", ""),
                submitted_at=submitted,
                latest_submitted_at=submitted,
                ended_at=ended_at,
                end_reason="LEGACY_SOURCE_COMPLETED"
                if item["source_status"] == "已完成"
                else "DEADLINE"
                if expired
                else "LEGACY_REVIEWED_ENDED"
                if ended
                else "",
            )
            RecruitmentRequestRevision.objects.create(
                request=request,
                version=1,
                snapshot=snapshot,
                submitted_by_id=item["applicant_user_id"],
                idempotency_key=f"legacy:{rid}",
                request_hash=fingerprint,
                submitted_at=submitted,
            )
            RecruitmentRequestEvent.objects.create(
                request=request,
                action="IMPORTED",
                actor=actor,
                version=1,
                details={
                    "record_id": rid,
                    "source_status": item["source_status"],
                    "migration_note": item["migration_note"],
                    "approval_history": "历史审批记录未提供",
                    "import_hash": fingerprint,
                },
            )
    return {"applied": True, "items": results}
