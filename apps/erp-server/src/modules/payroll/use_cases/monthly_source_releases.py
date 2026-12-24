"""读取上游已封板的内容寻址发布件。没有写入口，不解析工资表或按姓名拼接。"""

import hashlib
import json
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, timedelta

from django.conf import settings
from django.core.files.storage import default_storage
from django.views.decorators.debug import sensitive_variables

from .salary_source_claims import source_conflicts
from .salary_source_details import (
    DETAIL_FIELD,
    SOCIAL_COLUMNS,
    normalize_source_rows,
    social_fee_month,
)

logger = logging.getLogger(__name__)
MAX_SIZE = 8 * 1024 * 1024
MAX_PEOPLE = 20_000
ALLOWED = {
    "benefits": frozenset(
        (
            "AJ",
            "AK",
            "commute_eligible",
            "retention_eligible",
            "trainee_eligible",
            "special_details",
        )
    ),
    "performance": frozenset(("AH", "AI")),
    "training": frozenset(("AO", "payable_ids")),
    "insurance": frozenset((*SOCIAL_COLUMNS, "payment_details")),
}
_cache = ContextVar("monthly_salary_published_sources", default=None)


@contextmanager
def source_read_scope():
    """只在一次已授权的操作内复用同一版本，避免对账逐页重读私有对象。"""
    if _cache.get() is not None:
        yield
        return
    token = _cache.set({})
    try:
        yield
    finally:
        _cache.reset(token)


def _unique(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError("duplicate_key")
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ValueError("invalid_number")


@sensitive_variables()
def _load(group, period, manifest):
    if not isinstance(manifest, dict):
        return {"state": "INVALID"}
    digest = manifest.get("sha256")
    ref = manifest.get("source_ref")
    version = manifest.get("version")
    if (
        not isinstance(digest, str)
        or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        or not isinstance(ref, str)
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", ref) is None
        or type(version) is not int
        or version < 1
    ):
        return {"state": "INVALID"}
    path = f"payroll/upstream-releases/{group}/{period}/{digest}.json"
    try:
        # 有的 Storage.open 会先下载整个对象，所以也预检远端 size，并对实际读取再次限制。
        if not 0 < default_storage.size(path) <= MAX_SIZE:
            return {"state": "INVALID"}
        with default_storage.open(path, "rb") as stream:
            raw = stream.read(MAX_SIZE + 1)
    except Exception:
        # 存储适配器可能把凭据或对象名带入底层异常，绝不直接输出异常文本。
        logger.warning("工资上游发布件不可读：%s %s", group, period)
        return {"state": "UNAVAILABLE"}
    if len(raw) > MAX_SIZE or hashlib.sha256(raw).hexdigest() != digest:
        return {"state": "INVALID"}
    try:
        data = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid_constant
        )
    except (UnicodeError, ValueError, RecursionError):
        return {"state": "INVALID"}
    if (
        not isinstance(data, dict)
        or data.get("state") != "CONFIRMED"
        or data.get("source") != group
        or data.get("salary_month") != period
        or type(data.get("version")) is not int
        or data["version"] != version
        or data.get("source_ref") != ref
    ):
        return {"state": "INVALID"}
    rows = data.get("rows")
    if not isinstance(rows, dict) or len(rows) > MAX_PEOPLE:
        return {"state": "INVALID"}
    selected = {}
    for key, row in rows.items():
        if (
            not re.fullmatch(r"[1-9][0-9]{0,18}", key)
            or int(key) >= 2**63
            or not isinstance(row, dict)
            or not row.keys() <= ALLOWED[group]
        ):
            return {"state": "INVALID"}
        selected[int(key)] = row
    return {
        "state": "CONFIRMED",
        "source_ref": ref,
        "version": version,
        "salary_month": period,
        "rows": selected,
        **({"source_digest": digest} if group in DETAIL_FIELD else {}),
        "fee_month": data.get("fee_month"),
        "mapping_ref": data.get("mapping_ref"),
    }


@sensitive_variables()
def _competing_social_keys(month, fee):
    # 一个费款月只可能对应两个工资月。只比较可独立验真的已核发布件，直接读原件避免相互递归。
    from .social_security import confirmed_social_security_release

    other = fee if month != fee else (fee - timedelta(days=1)).replace(day=1)
    period = other.strftime("%Y-%m")
    registry = settings.PAYROLL_MONTHLY_SOURCE_RELEASES.get(period)
    data = None
    try:
        candidate = confirmed_social_security_release(month=other)
    except ValueError:
        candidate = None
    if candidate is not None and candidate.get("state") == "CONFIRMED":
        data = candidate
    elif isinstance(registry, dict) and "insurance" in registry:
        data = _load("insurance", period, registry["insurance"])
    if not data or data["state"] != "CONFIRMED":
        return set()
    try:
        if social_fee_month(other, data.get("fee_month"), data.get("mapping_ref")) != fee:
            return set()
        rows = normalize_source_rows("insurance", period, data["rows"])
    except ValueError:
        return set()
    return {line["detail_id"] for row in rows.values() for line in row["payment_details"]}


@sensitive_variables()
def _release(group, month):
    if type(month) is not date or month.day != 1 or group not in ALLOWED:
        raise ValueError("无效的上游供数请求")
    period = month.strftime("%Y-%m")
    registry = settings.PAYROLL_MONTHLY_SOURCE_RELEASES.get(period, {})
    if not isinstance(registry, dict):
        return {"state": "INVALID"}
    cache = _cache.get()
    key = (group, period)
    if cache is not None and key in cache:
        return cache[key]
    data = None
    if group in ("benefits", "training"):
        from .native_salary_inputs import native_release

        data = native_release(group, month)
    if group == "performance":
        from .. import commissions_services

        candidate = commissions_services.confirmed_performance(month=month)
        if candidate["state"] == "CONFIRMED":
            data = candidate
        elif group not in registry:
            from ..models import (
                PayrollCommissionBatch,
                PayrollCommissionFinalResult,
                ProfitCommissionBatch,
            )

            if not ProfitCommissionBatch.objects.filter(month=month).exists():
                p1_batch = (
                    PayrollCommissionBatch.objects.filter(month=month, status="ACTIVE")
                    .order_by("-batch_version", "-pk")
                    .first()
                )
                p1_rows = (
                    list(PayrollCommissionFinalResult.objects.filter(month=month))
                    if p1_batch is not None
                    else []
                )
                if p1_batch is not None and p1_rows:
                    data = {
                        "state": "CONFIRMED",
                        "source_ref": f"phase1-commission:{p1_batch.pk}",
                        "version": p1_batch.batch_version,
                        "salary_month": period,
                        "rows": {
                            r.person_id: {"AH": format(r.final_commission, ".2f")} for r in p1_rows
                        },
                        "row_versions": {r.person_id: p1_batch.batch_version for r in p1_rows},
                        "basis_digests": {
                            r.person_id: hashlib.sha256(
                                f"p1-comm:{p1_batch.pk}:{r.person_id}:{r.final_commission:.2f}".encode()
                            ).hexdigest()
                            for r in p1_rows
                        },
                    }
    if group == "insurance":
        from .social_security import confirmed_social_security_release

        try:
            candidate = confirmed_social_security_release(month=month)
        except ValueError:
            candidate = {"state": "INVALID"}
        if candidate is not None:
            data = candidate
    if data is None:
        data = (
            _load(group, period, registry[group])
            if group in registry
            else {"state": "NOT_PUBLISHED"}
        )
    if group in DETAIL_FIELD and data["state"] == "CONFIRMED":
        try:
            source_month = (
                social_fee_month(month, data.get("fee_month"), data.get("mapping_ref"))
                if group == "insurance"
                else month
            )
            rows = normalize_source_rows(group, period, data["rows"])
        except ValueError:
            data = {"state": "INVALID"}
        else:
            data = {
                **data,
                "rows": rows,
                "blocked_people": source_conflicts(
                    group,
                    month,
                    source_month,
                    rows,
                    competing_keys=_competing_social_keys(month, source_month)
                    if group == "insurance"
                    else (),
                ),
            }
    if cache is not None:
        cache[key] = data
    return data


@sensitive_variables()
def read_publication(group, *, month, person_ids):
    data = _release(group, month)
    if data["state"] != "CONFIRMED":
        return data.copy()
    zero_fill = group == "insurance" and data.get("native_complete") is True
    selected = {}
    for pid in person_ids:
        if pid in data["rows"]:
            selected[pid] = dict(data["rows"][pid])
        elif zero_fill:
            selected[pid] = {
                "AW": "0.00",
                "AX": "0.00",
                "AY": "0.00",
                "employer_social": "0.00",
                "payment_details": [],
            }
    if group not in DETAIL_FIELD:
        return {**data, "rows": selected}
    field = DETAIL_FIELD[group]
    for row in selected.values():
        row[field] = [dict(detail) for detail in row[field]]
    blocked = {pid: reason for pid, reason in data["blocked_people"].items() if pid in selected}
    for pid in blocked:
        if group == "insurance":
            del selected[pid]
        else:
            selected[pid].pop("AK", None)
            selected[pid].pop("special_details", None)
    return {**data, "rows": selected, "blocked_people": blocked}


_SOURCE_LABELS = {
    "benefits": "补贴数据（请先执行「同步补贴与培训数据」）",
    "training": "培训补贴数据（请先执行「同步补贴与培训数据」）",
    "performance": "提成与绩效数据（请先在「项目利润提成」确认发布）",
    "insurance": "社保五险实缴数据（请先在「社保五险管理」完成对账确认）",
}


def published_people_diagnostics(month):
    """返回参与核对的人员集合以及未就绪的上游来源中文清单。"""
    from ninja.errors import HttpError

    ids = set()
    missing = []
    for group in ("benefits", "training", "performance", "insurance"):
        source = _release(group, month)
        if source["state"] != "CONFIRMED":
            state_hint = (
                "读取或校验失败" if source["state"] in ("INVALID", "UNAVAILABLE") else "尚未确认"
            )
            missing.append(f"{_SOURCE_LABELS[group]}{state_hint}")
            continue
        ids.update(source["rows"])
        if len(ids) > MAX_PEOPLE:
            raise HttpError(422, "归属月核定名单超过可核对范围")
    return ids, missing


def published_people(month):
    """应付/代扣源中有额或显式零的人同样参与核对，不能被没有封口行的查询排除。"""
    ids, missing = published_people_diagnostics(month)
    return ids, not missing
