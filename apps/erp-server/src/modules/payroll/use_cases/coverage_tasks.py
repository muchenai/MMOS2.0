"""预检只读；待办、提交、成功/失败回执各自独立，不用名单变化覆盖已办理事实。"""

import json
from hashlib import sha256
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError
from PIL import Image
from pypdf import PdfReader

from ..models import PayrollEntity
from ..models.benefit_coverage import (
    CoverageEvidence,
    CoverageIncidentRecord,
    CoverageProfile,
    CoverageTask,
)
from .coverage_common import (
    MAX_FILE,
    authorize,
    batch_slot,
    crypt,
    current_day,
    lock_domain,
    money,
    month_start,
    outcome,
    parse_day,
    period,
    policy,
    signature,
    stored_profile_detail,
)
from .coverage_facts import desired, plan, read_facts, require_plan_digest
from .payroll_audit import record_payroll_sensitive_audit


def precheck(actor, kind):
    authorize(actor, kind, "generate")
    day = current_day()
    cfg = policy(kind, day)
    rows, issues, facts = plan(kind, day, cfg)
    digest = signature([cfg, day, rows, issues])
    person_ids = {r["person_id"] for r in rows if r.get("person_id")} | {
        i["person_id"] for i in issues if i.get("person_id")
    }
    entity_ids = {r["entity_id"] for r in rows if r.get("entity_id")} | {
        i["entity_id"] for i in issues if i.get("entity_id")
    }
    entity_labels = (
        {
            str(eid): name
            for eid, name in PayrollEntity.objects.filter(pk__in=entity_ids).values_list(
                "pk", "name"
            )
        }
        if entity_ids
        else {}
    )
    person_labels = {}
    for pid in person_ids:
        fact = facts.get(pid) or {}
        name = (fact.get("name") or "").strip()
        emp_no = (fact.get("employee_no") or "").strip()
        if name and emp_no:
            person_labels[str(pid)] = f"{name} · {emp_no}"
        elif name or emp_no:
            person_labels[str(pid)] = name or emp_no
    return {
        "day": day,
        "digest": digest,
        "rows": rows,
        "issues": issues,
        "person_labels": person_labels,
        "entity_labels": entity_labels,
    }


def generate(user, kind, *, preview_digest, day=None):
    day = day or current_day()
    cfg = policy(kind, day)
    rows, issues, facts = plan(kind, day, cfg, lock=True)
    unverified = {issue["person_id"] for issue in issues} | {
        pid for pid, fact in facts.items() if fact["assignment_conflict"]
    }
    digest = signature([cfg, day, rows, issues])
    if preview_digest is not None:
        require_plan_digest(preview_digest, digest)
    candidates = {r["source_key"] for r in rows}
    for t in (
        CoverageTask.objects.select_for_update()
        .filter(
            profile__kind=kind,
            status__in=("PENDING", "FAILED"),
            source__in=(
                "ENTITY_TRANSFER",
                "HR_EFFECTIVE",
                "STOP_LEFT",
                "STOP_FULL_TIME",
                "STOP_TRANSFER_ONLINE",
            ),
        )
        .exclude(source_key__in=candidates)
        .filter(profile__person_id__in=facts)
        .exclude(profile__person_id__in=unverified)
    ):
        # 不因 HR 暂时缺字段、主库读取失败或人从列表消失而撤销原待办。
        t.status, t.version = "VOID", t.version + 1
        t.save(update_fields=("status", "version"))
    count = 0
    for r in rows:
        p, _ = CoverageProfile.objects.get_or_create(
            kind=kind, person_id=r["person_id"], entity_id=r["entity_id"]
        )
        if p.tasks.filter(status__in=("PENDING", "SUBMITTED", "FAILED")).exists():
            continue
        t, created = CoverageTask.objects.get_or_create(
            source_key=r["source_key"],
            defaults={
                "profile": p,
                "source": r["source"],
                "action": r["action"],
                "event_on": r["event_on"],
                "batch_month": r["batch_month"],
                "round": r["round"],
                "rule_digest": signature(cfg),
            },
        )
        if not created and t.status == "VOID":
            t.status, t.version = "PENDING", t.version + 1
            t.rule_digest = signature(cfg)
            t.save(update_fields=("status", "version", "rule_digest"))
            created = True
        count += int(created)
    if count and user is None:
        record_payroll_sensitive_audit(
            actor=None,
            action="coverage.auto_generate",
            object_type="coverage_scan",
            object_id=day.isoformat(),
            detail={"kind": kind, "count": count, "digest": digest},
        )
    return outcome(status="GENERATED", count=count, fingerprint=digest)


def save_profile(
    user,
    kind,
    *,
    profile_id,
    expected_version,
    city,
    account,
    base,
    personal_rate,
    employer_rate,
    note,
):
    if kind != "FUND":
        raise HttpError(422, "责任险的人员资料只读自主库")
    p = get_object_or_404(CoverageProfile.objects.select_for_update(), pk=profile_id, kind=kind)
    if p.version != expected_version:
        raise HttpError(409, "档案版本已变化")
    city, account = city.strip(), account.strip()
    old_account, old_note = stored_profile_detail(p)
    if note is None:
        note = old_note
    # 即使本次换号，旧备注里引用过的完整账号也不能重新变为可见。
    if old_account and old_account != account:
        note = note.replace(old_account, "****")
    if not city or len(city) > 80 or not account or len(account) > 80 or len(note) > 500:
        raise HttpError(422, "请填写缴存城市、完整缴存账号，备注最多 500 字")
    p.base = money(base)
    p.personal_rate = money(personal_rate, scale=4, ceiling="100")
    p.employer_rate = money(employer_rate, scale=4, ceiling="100")
    p.city, p.account_tail = city, account[-4:]
    p.key_version, enc = crypt(
        json.dumps({"account": account, "note": note}, ensure_ascii=False).encode()
    )
    p.private_detail = enc.decode()
    p.version += 1
    p.save()
    return outcome(p, status=p.state)


def manual_request(
    user, kind, *, profile_id, expected_version, action, event_on, fee_month, reason
):
    p = get_object_or_404(CoverageProfile.objects.select_for_update(), pk=profile_id, kind=kind)
    day = current_day()
    event, fee = parse_day(event_on), month_start(fee_month)
    if expected_version != p.version or event > day or not reason.strip() or len(reason) > 500:
        raise HttpError(409, "请核对档案版本、实际日期和办理事由")
    allowed = ({"DEFER", "BACKPAY", "ADD"} if kind == "FUND" else set()) | {"STOP"}
    if (
        action not in allowed
        or (action == "STOP" and p.state != "ACTIVE")
        or (action in ("ADD", "DEFER") and p.state == "ACTIVE")
    ):
        raise HttpError(409, "当前状态不支持该手工办理")
    if action == "BACKPAY" and (
        p.state not in ("DEFERRED", "ACTIVE", "STOPPED")
        or fee > period(day)
        or not p.person.hire_date
        or fee < period(p.person.hire_date)
        or p.tasks.filter(action="BACKPAY", status="SUCCESS", fee_month=fee).exists()
    ):
        raise HttpError(409, "补缴费款月重复或无历史缴存依据")
    cfg = policy(kind, day)
    if action in ("DEFER", "ADD"):
        _ensure_eligible(p, cfg, day)
    pending = (
        p.tasks.select_for_update().filter(status__in=("PENDING", "SUBMITTED", "FAILED")).first()
    )
    if pending and action == "DEFER" and pending.status == "PENDING" and pending.action == "ADD":
        pending.status, pending.version = "VOID", pending.version + 1
        pending.save(update_fields=("status", "version"))
    elif pending:
        raise HttpError(409, "仍有未处理任务，请先处理原任务")
    batch, rnd = batch_slot(kind, event)
    t = CoverageTask.objects.create(
        profile=p,
        event_on=event,
        action=action,
        batch_month=batch,
        round=rnd,
        fee_month=fee,
        source="MANUAL",
        source_key=signature([p.pk, action, event, fee, p.version]),
        rule_digest=signature(cfg),
    )
    reason_key, reason_bytes = crypt(reason.encode())
    protected_reason = reason_bytes.decode()
    record_payroll_sensitive_audit(
        actor=user,
        action="coverage.manual_request",
        object_type="coverage_task",
        object_id=t.pk,
        detail={
            "action": action,
            "fee_month": str(fee),
            "reason_encrypted": protected_reason,
            "key_version": reason_key,
        },
    )
    p.version += 1
    p.save(update_fields=("version",))
    return outcome(t)


def _ensure_eligible(p, cfg, day):
    facts = read_facts(day, person_ids=[p.person_id], lock=True)
    owner, _ = (
        desired(
            p.kind,
            facts[p.person_id],
            cfg,
            set(PayrollEntity.objects.filter(is_enabled=True).values_list("pk", flat=True)),
        )
        if p.person_id in facts
        else (None, None)
    )
    if owner != p.entity_id:
        raise HttpError(409, "人员或主体资格已变化，不能凭过期待办增加在保")
    return facts[p.person_id]


def task_for(kind, task_id, version, states):
    t = get_object_or_404(
        CoverageTask.objects.select_related("profile").select_for_update(of=("self",)),
        profile__kind=kind,
        pk=task_id,
    )
    if t.version != version or t.status not in states:
        raise HttpError(409, "任务流转或版本已变化，请刷新")
    return t


def _business_valid(t, day):
    p = t.profile
    if t.action in ("ADD", "DEFER"):
        fact = _ensure_eligible(p, policy(p.kind, day), day)
        if t.source != "MANUAL" and fact["event_on"] and fact["event_on"] > t.event_on:
            raise HttpError(409, "已有更新的主库生效事实，不得继续办理原增员")
    if t.source != "MANUAL" and t.action == "STOP":
        proposals, _, _ = plan(
            p.kind, day, policy(p.kind, day), lock=True, person_ids=[p.person_id]
        )
        if not any(r["source_key"] == t.source_key for r in proposals):
            raise HttpError(409, "减员依据已失效，不得以旧回执停止当前在保")


def submit(user, kind, *, task_id, expected_version):
    t = task_for(kind, task_id, expected_version, ("PENDING", "FAILED"))
    _business_valid(t, current_day())
    t.status, t.version = "SUBMITTED", t.version + 1
    t.save(update_fields=("status", "version"))
    return outcome(t)


def read_upload(file):
    try:
        file.seek(0)
        body = file.read(MAX_FILE + 1)
    except (AttributeError, OSError, ValueError):
        raise HttpError(422, "无法读取上传文件") from None
    if not body or len(body) > MAX_FILE:
        raise HttpError(422, "文件为空或超过 2 MiB")
    return body, sha256(body).hexdigest()


def stage_evidence(user, kind, *, task_id, expected_version, body, fingerprint):
    t = task_for(kind, task_id, expected_version, ("SUBMITTED",))
    try:
        if body.startswith(b"%PDF-"):
            pdf = PdfReader(BytesIO(body), strict=True)
            if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 100:
                raise ValueError
        else:
            with Image.open(BytesIO(body), formats=("JPEG", "PNG")) as img:
                if img.width * img.height > 20_000_000:
                    raise ValueError
                img.verify()
    except Exception:
        raise HttpError(422, "回执须为可读的 PDF、PNG 或 JPEG 文件") from None
    if t.receipts.filter(fingerprint=fingerprint).exclude(outcome="").exists():
        raise HttpError(409, "已经办理过的回执不能作为新一次办理依据")
    version, encrypted = crypt(body)
    e, _ = CoverageEvidence.objects.get_or_create(
        task=t,
        task_version=t.version,
        fingerprint=fingerprint,
        defaults={"actor": user, "key_version": version, "encrypted_stage": encrypted},
    )
    if e.archive_state != "READY":

        def dispatch():
            from ..coverage_tasks import archive

            try:
                archive.delay(e.pk)
            except Exception:
                CoverageEvidence.objects.filter(pk=e.pk, archive_state="PENDING").update(
                    archive_state="FAILED"
                )

        transaction.on_commit(dispatch, robust=True)
    return outcome(e, status=e.archive_state, fingerprint=e.fingerprint)


def archive_evidence(evidence_id):
    with transaction.atomic():
        e = CoverageEvidence.objects.select_for_update().get(pk=evidence_id)
        if e.archive_state == "READY":
            return True
        try:
            encrypted = bytes(e.encrypted_stage)
            # 若上次已上传但数据库尚未提交就中断，按同一密文指纹复用私有对象。
            path = f"payroll/coverage/receipts/{e.pk}/{sha256(encrypted).hexdigest()}.enc"
            if default_storage.exists(path):
                if default_storage.size(path) != len(encrypted):
                    raise ValueError("coverage_archive_size_mismatch")
                with default_storage.open(path, "rb") as stream:
                    if stream.read(len(encrypted) + 1) != encrypted:
                        raise ValueError("coverage_archive_digest_mismatch")
            else:
                path = default_storage.save(path, ContentFile(encrypted))
        except Exception:
            e.archive_state = "FAILED"
            e.save(update_fields=("archive_state",))
            return False
        e.archive_state, e.storage_path, e.encrypted_stage = "READY", path, None
        e.save(update_fields=("archive_state", "storage_path", "encrypted_stage"))
        return True


def receipt(
    user, kind, *, task_id, expected_version, evidence_id, success, effective_on, fee_month
):
    t = task_for(kind, task_id, expected_version, ("SUBMITTED",))
    p = CoverageProfile.objects.select_for_update().get(pk=t.profile_id)
    e = get_object_or_404(
        CoverageEvidence.objects.select_for_update(), pk=evidence_id, task=t, task_version=t.version
    )
    if e.archive_state != "READY" or e.outcome:
        raise HttpError(409, "需先上传并成功归档本次提交的回执")
    day = current_day()
    if success:
        effective, fee = parse_day(effective_on), month_start(fee_month)
        if (kind == "LIABILITY" and fee != period(effective)) or (
            kind == "FUND" and fee > batch_slot("FUND", day.replace(day=16))[0]
        ):
            raise HttpError(409, "回执费款月与实际生效期间不符，不接受远期推算")
        if (
            effective > day
            or (
                t.action != "BACKPAY"
                and (effective < t.event_on or (p.effective_on and effective < p.effective_on))
            )
            or (t.fee_month and t.fee_month != fee)
        ):
            raise HttpError(409, "回执生效日期或费款月与任务不符")
        _business_valid(t, day)
        if t.action != "BACKPAY" and fee < max(
            filter(None, (p.start_month, p.stop_month, period(t.event_on))), default=fee
        ):
            raise HttpError(409, "普通增减员不得倒写早于当前事实的费款月")
        if t.action == "ADD":
            if kind == "FUND" and not (
                p.city
                and p.private_detail
                and p.base is not None
                and p.personal_rate is not None
                and p.employer_rate is not None
            ):
                raise HttpError(409, "请先核实缴存账号、缴存基数与个人/单位比例")
            if CoverageProfile.objects.filter(
                kind=kind, person_id=p.person_id, state="ACTIVE"
            ).exists():
                raise HttpError(409, "本人已有在保主体；主体转移须先取得原主体减员回执")
            p.state, p.start_month, p.stop_month = "ACTIVE", fee, None
        elif t.action == "STOP":
            if p.state != "ACTIVE":
                raise HttpError(409, "仅可办理实际在保人员的封存或退保")
            p.state, p.stop_month = "STOPPED", fee
        elif t.action == "DEFER":
            p.state = "DEFERRED"
        if t.action != "BACKPAY":
            p.effective_on = effective
        p.version += 1
        p.save(update_fields=("state", "start_month", "stop_month", "effective_on", "version"))
        t.fee_month, t.effective_on = fee, effective
    t.status = "SUCCESS" if success else "FAILED"
    t.handled_at, t.version = timezone.now(), t.version + 1
    t.save(update_fields=("status", "fee_month", "effective_on", "handled_at", "version"))
    e.outcome = t.status
    e.save(update_fields=("outcome",))
    return outcome(t, fingerprint=e.fingerprint)


def daily_generate(kind, day):
    with transaction.atomic():
        lock_domain()
        return generate(None, kind, preview_digest=None, day=day)


def save_incident(
    user,
    kind,
    *,
    profile_id,
    note,
    body=None,
    fingerprint="",
    filename="",
):
    if kind != "LIABILITY":
        raise HttpError(422, "出险备注与附件留痕仅适用于雇主责任险人员记录")
    p = get_object_or_404(
        CoverageProfile.objects.select_for_update(), pk=profile_id, kind="LIABILITY"
    )
    clean_note = (note or "").strip()
    if not clean_note or len(clean_note) > 500:
        raise HttpError(422, "出险补充备注不能为空且最多 500 字")
    key_ver, encrypted, storage_path, archive_state, clean_name = "", None, "", "NONE", ""
    if body is not None:
        try:
            if body.startswith(b"%PDF-"):
                pdf = PdfReader(BytesIO(body), strict=True)
                if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 100:
                    raise ValueError
            else:
                with Image.open(BytesIO(body), formats=("JPEG", "PNG")) as img:
                    if img.width * img.height > 20_000_000:
                        raise ValueError
                    img.verify()
        except Exception:
            raise HttpError(422, "出险附件须为可读的 PDF、PNG 或 JPEG 文件") from None
        key_ver, encrypted_bytes = crypt(body)
        clean_name = (filename or "incident.bin").strip()[:200]
        try:
            path = f"payroll/coverage/incidents/{p.pk}/{sha256(encrypted_bytes).hexdigest()}.enc"
            if not default_storage.exists(path):
                path = default_storage.save(path, ContentFile(encrypted_bytes))
            storage_path, archive_state = path, "READY"
        except Exception:
            encrypted, archive_state = encrypted_bytes, "STAGED"
    rec = CoverageIncidentRecord.objects.create(
        profile=p,
        note=clean_note,
        attachment_name=clean_name,
        fingerprint=fingerprint,
        encrypted_stage=encrypted,
        key_version=key_ver,
        storage_path=storage_path,
        archive_state=archive_state,
        actor=user,
    )
    record_payroll_sensitive_audit(
        actor=user,
        action="coverage.incident_recorded",
        object_type="coverage_incident",
        object_id=rec.pk,
        person_id=p.person_id,
        reason=clean_note,
        detail={
            "profile_id": p.pk,
            "has_attachment": body is not None,
            "archive_state": archive_state,
            "fingerprint": fingerprint,
        },
    )
    return outcome(rec, status="RECORDED", fingerprint=fingerprint or None)
