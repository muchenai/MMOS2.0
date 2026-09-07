"""通讯录同步前的只读预检；不是人员主库，也不执行自动建人、停用或离职。"""

import hashlib
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class IdentityRecord:
    tenant_key: str
    open_id: str
    employee_no: str


@dataclass(frozen=True)
class PreflightResult:
    fingerprint: str
    count: int


def validate_snapshot(*, app_id, tenant_key, records, complete):
    """完整拉取后校验租户和唯一性；分页未完成/字段缺失时拒绝产出可执行计划。"""
    if not complete or not app_id or not tenant_key:
        raise ValueError("snapshot_incomplete")
    identities, employees, normalized = set(), set(), []
    for record in records:
        if record.tenant_key != tenant_key:
            raise ValueError("tenant_mismatch")
        if (
            not all(
                isinstance(value, str) and value.strip() == value and value
                for value in (record.open_id, record.employee_no)
            )
            or len(record.open_id) > 128
            or len(record.employee_no) > 64
        ):
            raise ValueError("identity_incomplete")
        if record.open_id in identities or record.employee_no in employees:
            raise ValueError("identity_duplicate")
        identities.add(record.open_id)
        employees.add(record.employee_no)
        normalized.append((record.open_id, record.employee_no))
    payload = json.dumps([app_id, tenant_key, sorted(normalized)], ensure_ascii=False)
    return PreflightResult(hashlib.sha256(payload.encode()).hexdigest(), len(normalized))
