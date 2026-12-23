"""保障领域公共门禁、版本化规则和可安全重放的写回执。"""

import json
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from uuid import UUID

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.utils import timezone
from ninja.errors import HttpError

from ..models.benefit_coverage import CoverageOperation, CoverageRuleConfig
from .payroll_access import PERM_EXPORT_SENSITIVE, require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit
from .statutory_batches_config import digest, month_start, month_text, positive

VIEW = {"FUND": "payroll.view_housing_fund", "LIABILITY": "payroll.view_intern_liability"}
MANAGE = {"FUND": "payroll.manage_housing_fund", "LIABILITY": "payroll.manage_intern_liability"}
CONFIRM = "payroll.confirm_liability_bills"
MAX_FILE = 2 * 1024 * 1024
MAX_ROWS = 5000


def authorize(actor, kind, action="read"):
    if (
        kind not in VIEW
        or (action.startswith("bill") and kind != "LIABILITY")
        or (action.startswith("incident") and kind != "LIABILITY")
    ):
        raise HttpError(422, "保障项目与操作不匹配")
    user = require_payroll_permission(actor, VIEW[kind])
    if action not in ("read", "export"):
        require_payroll_permission(user, CONFIRM if action == "bill-confirm" else MANAGE[kind])
    if action == "export":
        require_payroll_permission(user, PERM_EXPORT_SENSITIVE)
    return user


def period_end(m):
    return m.replace(day=monthrange(m.year, m.month)[1])


def period(d):
    return d.replace(day=1)


def batch_slot(kind, event_on):
    if kind == "LIABILITY":
        return period(event_on), "MONTH"
    if event_on.day <= 15:
        return period(event_on), "MID_MONTH"
    return period_end(event_on) + timedelta(days=1), "EARLY_MONTH"


def json_value(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def signature(value):
    return digest("coverage", json_value(value))


def lock_domain():
    # 还不存在的档案/回执也要锁：与实缴确认共享同一事务锁。锁序为工资月→保障→实体。
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [217, 68])


def _validate_policy_dict(cfg):
    if not isinstance(cfg, dict) or not all(
        isinstance(cfg.get(k), str) and cfg[k].strip() for k in ("version", "source_ref")
    ):
        raise ValueError
    opt_ins = cfg.get("opt_in_person_ids", [])
    if (
        not isinstance(opt_ins, list)
        or not all(positive(i) for i in opt_ins)
        or len(set(opt_ins)) != len(opt_ins)
    ):
        raise ValueError
    links = cfg["source_entities"]
    if not isinstance(links, dict) or not links or any(not positive(v) for v in links.values()):
        raise ValueError
    if any(
        not isinstance(k, str)
        or len(k.split(":")) != 2
        or k.split(":")[0] not in ("company", "payroll")
        or not k.split(":")[1].isdigit()
        for k in links
    ):
        raise ValueError
    return cfg


def policy(kind, month):
    """本月投保主体映射与版本化规则：以界面或 CLI 发布的 CoverageRuleConfig 为准。

    环境变量 PAYROLL_BENEFIT_COVERAGE_CONFIG 只作初始化：本月没有任何已发布规则覆盖时
    才读取，不再静默覆盖已发布的规则。
    """
    try:
        m_start = month.replace(day=1) if type(month) is date else month_start(month)
        db_row = (
            CoverageRuleConfig.objects.filter(
                kind=kind, effective_from_month__lte=m_start, is_active=True
            )
            .order_by("-effective_from_month", "-version", "-pk")
            .first()
        )
        if db_row is not None:
            raw_json = db_row.config_json if isinstance(db_row.config_json, dict) else {}
            cfg = {
                **raw_json,
                "version": db_row.version_label,
                "source_ref": db_row.source_ref,
            }
            return _validate_policy_dict(cfg)
        raw = getattr(settings, "PAYROLL_BENEFIT_COVERAGE_CONFIG", {})
        if isinstance(raw, dict) and "months" in raw:
            return _validate_policy_dict(raw["months"][month_text(month)][kind])
        raise KeyError
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HttpError(
            409, "本月参保主体与办理规则未经确认，请先点击「配置办理规则」完成配置后再操作"
        ) from None


def save_rule_config(
    user,
    kind,
    *,
    effective_from_month,
    version_label,
    source_ref,
    source_entities,
    opt_in_person_ids=None,
    billing_mode=None,
    refund_mode=None,
    refund_starts=None,
    cutoff_day=None,
    warn_before_days=None,
    monthly_premium=None,
    variance_threshold=None,
    change_columns=None,
    bill_columns=None,
):
    from ..models import PayrollEntity

    m_start = month_start(effective_from_month)
    v_label = (version_label or "").strip()
    s_ref = (source_ref or "").strip()
    default_change_cols = {
        "employee_no": "员工编号",
        "name": "姓名",
        "entity_name": "参保主体",
        "action": "办理类别",
        "event_on": "变动日期",
        "document_tail": "证件尾号",
    }
    if kind == "LIABILITY":
        default_change_cols["location"] = "工作地点"
        default_change_cols["position"] = "岗位"
    resolved_change_cols = change_columns if change_columns is not None else default_change_cols
    resolved_bill_cols = (
        bill_columns
        if bill_columns is not None
        else (
            {"employee_no": "员工编号", "premium": "缴费", "refund": "退费"}
            if kind == "LIABILITY"
            else None
        )
    )
    cfg_payload = {
        "source_entities": {str(k): int(v) for k, v in (source_entities or {}).items()},
        "opt_in_person_ids": list(opt_in_person_ids or []),
        "change_columns": resolved_change_cols,
    }
    if cutoff_day is not None:
        cfg_payload["cutoff_day"] = int(cutoff_day)
    if warn_before_days is not None:
        cfg_payload["warn_before_days"] = int(warn_before_days)
    if variance_threshold is not None:
        money(variance_threshold)
        cfg_payload["variance_threshold"] = str(variance_threshold)
    if kind == "LIABILITY":
        b_mode = billing_mode or "FIXED"
        r_mode = refund_mode or "SAME_MONTH_ACTUAL"
        if b_mode == "FIXED" and not monthly_premium:
            raise HttpError(422, "固定月单价计费模式下必须填写人均月保费")
        if monthly_premium is not None:
            money(monthly_premium)
            cfg_payload["monthly_premium"] = str(monthly_premium)
        if r_mode == "CALENDAR_PRORATA":
            if b_mode != "FIXED" or refund_starts not in ("STOP_DAY", "DAY_AFTER_STOP"):
                raise HttpError(422, "按日历天退费须采用固定月单价并明确退保起算日")
            cfg_payload["refund_starts"] = refund_starts
        cfg_payload["billing_mode"] = b_mode
        cfg_payload["refund_mode"] = r_mode
        cfg_payload["cutoff_day"] = int(cutoff_day if cutoff_day is not None else 25)
        cfg_payload["warn_before_days"] = int(
            warn_before_days if warn_before_days is not None else 3
        )
        if resolved_bill_cols is not None:
            cfg_payload["bill_columns"] = resolved_bill_cols
    try:
        _validate_policy_dict({"version": v_label, "source_ref": s_ref, **cfg_payload})
    except ValueError:
        raise HttpError(
            422, "主体映射键格式须为 company:<ID> 或 payroll:<ID>，且不能为空"
        ) from None
    target_eids = set(cfg_payload["source_entities"].values())
    enabled_eids = set(
        PayrollEntity.objects.filter(pk__in=target_eids, is_enabled=True).values_list(
            "pk", flat=True
        )
    )
    if target_eids - enabled_eids:
        raise HttpError(422, "映射的目标发薪/参保主体不存在或已停用")
    existing = (
        CoverageRuleConfig.objects.select_for_update()
        .filter(kind=kind, effective_from_month=m_start)
        .first()
    )
    if existing is None:
        obj = CoverageRuleConfig.objects.create(
            kind=kind,
            effective_from_month=m_start,
            version_label=v_label,
            source_ref=s_ref,
            config_json=cfg_payload,
            is_active=True,
            version=1,
            updated_by=user,
        )
    else:
        existing.version_label = v_label
        existing.source_ref = s_ref
        existing.config_json = cfg_payload
        existing.is_active = True
        existing.version += 1
        existing.updated_by = user
        existing.save()
        obj = existing
    record_payroll_sensitive_audit(
        actor=user,
        action="coverage.rule_configured",
        object_type="coverage_rule_config",
        object_id=obj.pk,
        reason=s_ref,
        detail={
            "kind": kind,
            "effective_from_month": month_text(m_start),
            "version_label": v_label,
            "version": obj.version,
        },
    )
    return {
        "object_id": obj.pk,
        "status": "CONFIGURED",
        "version": obj.version,
        "count": len(cfg_payload["source_entities"]),
        "fingerprint": signature(cfg_payload),
    }


def money(value, *, scale=2, ceiling="999999999999.99"):
    try:
        if not isinstance(value, (str, Decimal)):
            raise ValueError
        n = Decimal(value)
        if not n.is_finite() or not 0 <= n <= Decimal(ceiling) or n.as_tuple().exponent < -scale:
            raise ValueError
        return n
    except (InvalidOperation, ValueError):
        raise HttpError(422, "金额或比例不是有效的非负十进制数") from None


def crypt(data):
    try:
        version = settings.PAYROLL_IDENTITY_ACTIVE_KEY
        return version, Fernet(settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS[version]).encrypt(data)
    except (ValueError, TypeError, KeyError, AttributeError):
        raise HttpError(503, "保障档案加密密钥不可用") from None


def stored_profile_detail(profile):
    if not profile.private_detail:
        return "", ""
    try:
        cipher = Fernet(settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS[profile.key_version])
        data = json.loads(cipher.decrypt(profile.private_detail.encode()))
        account, note = data["account"], data.get("note", "")
        if not isinstance(account, str) or not account or not isinstance(note, str):
            raise ValueError
        return account, note
    except Exception:
        raise HttpError(503, "资料暂不可读，请核对密钥版本") from None


def profile_note(profile):
    if not profile.private_detail:
        return None
    try:
        account, note = stored_profile_detail(profile)
        return note.replace(account, "****")
    except HttpError:
        return "资料暂不可读，请核对密钥版本"


def operation(actor, kind, action, key, payload, apply):
    user = authorize(actor, kind, action)
    if not isinstance(key, (str, UUID)) or not 1 <= len(str(key).strip()) <= 128:
        raise HttpError(422, "缺少有效幂等键")
    key_hash, payload_hash = signature(str(key)), signature([kind, action, payload])
    with transaction.atomic():
        lock_domain()
        old = CoverageOperation.objects.filter(actor=user, key_digest=key_hash).first()
        if old:
            if old.payload_digest != payload_hash:
                raise HttpError(409, "同一幂等键不可复用于不同操作或参数")
            return {"id": old.pk, **old.result}
        result = json_value(apply(user))
        record = CoverageOperation.objects.create(
            actor=user,
            kind=kind,
            action=action,
            key_digest=key_hash,
            payload_digest=payload_hash,
            result=result,
        )
        record_payroll_sensitive_audit(
            actor=user,
            action="coverage." + action,
            object_type="coverage_operation",
            object_id=record.pk,
            export_sha256=result.get("fingerprint", "") if action == "export" else "",
            detail={"kind": kind, **result},
        )
        return {"id": record.pk, **result}


def replay(actor, kind, action, operation_id):
    user = authorize(actor, kind, action)
    op = CoverageOperation.objects.filter(
        pk=operation_id, actor=user, kind=kind, action=action
    ).first()
    if not op:
        raise HttpError(404, "找不到本人的操作回执")
    return {"id": op.pk, **op.result}


def outcome(obj=None, *, status=None, count=1, fingerprint=None, **extra):
    return {
        "object_id": obj.pk if obj else None,
        "status": status or obj.status,
        "version": getattr(obj, "version", None),
        "count": count,
        "fingerprint": fingerprint,
        **extra,
    }


def current_day():
    return timezone.localdate(timezone=timezone.get_fixed_timezone(480))


def parse_day(value):
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise HttpError(422, "日期必须为 YYYY-MM-DD") from None


__all__ = ["month_start", "month_text"]
