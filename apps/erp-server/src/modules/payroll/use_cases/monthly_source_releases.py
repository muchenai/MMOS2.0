"""读取上游已封板的内容寻址发布件。没有写入口，不解析工资表或按姓名拼接。"""

import hashlib
import json
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date

from django.conf import settings
from django.core.files.storage import default_storage
from django.views.decorators.debug import sensitive_variables

logger = logging.getLogger(__name__)
MAX_SIZE = 8 * 1024 * 1024
MAX_PEOPLE = 20_000
ALLOWED = {
    "benefits": frozenset(
        ("AJ", "AK", "commute_eligible", "retention_eligible", "trainee_eligible")
    ),
    "performance": frozenset(("AH", "AI")),
    "training": frozenset(("AO",)),
    "insurance": frozenset(("AW", "AX", "AY")),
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
        "fee_month": data.get("fee_month"),
        "mapping_ref": data.get("mapping_ref"),
    }


@sensitive_variables()
def _release(group, month):
    if type(month) is not date or month.day != 1 or group not in ALLOWED:
        raise ValueError("无效的上游供数请求")
    period = month.strftime("%Y-%m")
    registry = settings.PAYROLL_MONTHLY_SOURCE_RELEASES.get(period, {})
    if not isinstance(registry, dict):
        return {"state": "INVALID"}
    if group not in registry:
        return {"state": "NOT_PUBLISHED"}
    cache = _cache.get()
    key = (group, period)
    if cache is not None and key in cache:
        data = cache[key]
    else:
        data = _load(group, period, registry[group])
        if cache is not None:
            cache[key] = data
    return data


@sensitive_variables()
def read_publication(group, *, month, person_ids):
    data = _release(group, month)
    if data["state"] != "CONFIRMED":
        return data.copy()
    return {
        **data,
        "rows": {pid: dict(data["rows"][pid]) for pid in person_ids if pid in data["rows"]},
    }


def published_people(month):
    """应付/代扣源中有额或显式零的人同样参与核对，不能被没有封口行的查询排除。"""
    from ninja.errors import HttpError

    ids = set()
    complete = True
    for group in ALLOWED:
        source = _release(group, month)
        if source["state"] != "CONFIRMED":
            complete = False
            continue
        ids.update(source["rows"])
        if len(ids) > MAX_PEOPLE:
            raise HttpError(422, "归属月核定名单超过可核对范围")
    return ids, complete
