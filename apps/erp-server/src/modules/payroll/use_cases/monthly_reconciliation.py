"""草稿级对账。按整个归属月、稳定主体 ID 汇总，不将分页或已齐人员小计算成全员金额。"""

from collections import defaultdict
from contextlib import contextmanager, suppress
from decimal import Decimal, localcontext

from django.conf import settings
from django.db import connection, transaction
from ninja.errors import HttpError

from .close_attribution import allocations, prepare_entity_context
from .monthly_adjustments import draft_month
from .monthly_salary_trial import _build_trial_rows, _month_queries
from .monthly_source_releases import published_people, source_read_scope
from .payroll_access import PERM_MONTHLY_SALARY_TRIAL, require_payroll_permission


@contextmanager
def consistent_read():
    # HTTP 及普通 CLI 读请求不处于外层事务，以同一 PostgreSQL 快照读完整月。
    # 已有事务的内部调用遵循调用者的事务边界（如 Django TestCase）。
    nested = connection.in_atomic_block
    with transaction.atomic():
        if not nested:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield


def _bucket():
    return {"people": 0, "ready": 0, "sums": {k: Decimal(0) for k in ("AU", "AS", "BA", "BB")}}


def _add(bucket, cols, ready):
    bucket["people"] += 1
    if ready:
        bucket["ready"] += 1
        for key in bucket["sums"]:
            bucket["sums"][key] += Decimal(cols[key])


def _out(bucket, entity, label):
    sums = bucket["sums"]
    complete = bucket["people"] > 0 and bucket["ready"] == bucket["people"]
    return {
        "entity_id": entity,
        "name": label,
        "people": bucket["people"],
        "ready_people": bucket["ready"],
        "totals": {k: format(v, ".2f") for k, v in sums.items()} if complete else None,
        "difference": format(sums["AU"] - sums["AS"] - sums["BA"] - sums["BB"], ".2f")
        if complete
        else None,
    }


def monthly_salary_reconciliation(actor, *, month):
    require_payroll_permission(actor, PERM_MONTHLY_SALARY_TRIAL)
    start = draft_month(month)
    company = _bucket()
    groups = defaultdict(_bucket)
    names = {}
    notes = []
    with consistent_read(), source_read_scope(), localcontext(prec=48):
        cycle, versions, people, end = _month_queries(start)
        if cycle is not None:
            unreconciled_ids, coverage = published_people(start)
            last = 0
            while True:
                page = list(people.filter(pk__gt=last).order_by("pk")[:100])
                if not page:
                    break
                by_id = {person.pk: person for person in page}
                config = settings.PAYROLL_CLOSE_CONFIG.get("periods", {}).get(
                    start.strftime("%Y-%m")
                )
                context = None
                if config:
                    # 未核准归属时只报告待补，不用末段代替。
                    with suppress(HttpError):
                        context = prepare_entity_context(start, by_id)
                for item in _build_trial_rows(cycle, versions, page, start, end):
                    columns = item["columns"]
                    entity = item["entity_id"]
                    label = columns["F"] or (f"主体 #{entity}" if entity else "主体待核对")
                    amounts_ready = all(columns[k] is not None for k in ("AU", "AS", "BA", "BB"))
                    if config:
                        if context and amounts_ready:
                            try:
                                parts = allocations(item, by_id[item["person_id"]], start, context)[
                                    "BANK"
                                ]
                            except HttpError:
                                parts = []
                            if parts:
                                _add(company, columns, True)
                                for part in parts:
                                    key = part["entity_id"]
                                    names[key] = part["entity_name"]
                                    _add(groups[key], part["columns"], True)
                                continue
                        entity, label, amounts_ready = None, "主体或计薪待核对", False
                    names[entity] = label
                    ready = entity is not None and amounts_ready
                    _add(company, columns, ready)
                    _add(groups[entity], columns, ready)
                unreconciled_ids.difference_update(person.pk for person in page)
                last = page[-1].pk
            if unreconciled_ids:
                count = len(unreconciled_ids)
                company["people"] += count
                groups[None]["people"] += count
                names[None] = "人员或主体待核对"
                notes.append(f"发布件中有 {count} 人无法关联人员主库，不纳入完整合计。")
            if not coverage:
                notes.append("未取得本月全部权威发布件，当前名单不能作为正式发薪名单。")
    result = _out(company, None, "全公司")
    if notes:
        result.update(totals=None, difference=None)
    state = (
        "NOT_SEALED"
        if cycle is None
        else "EMPTY"
        if not company["people"]
        else "BALANCED"
        if result["difference"] == "0.00"
        else "INCOMPLETE"
    )
    return {
        "month": start.strftime("%Y-%m"),
        "state": state,
        "company": result,
        "notes": notes,
        "entities": [_out(b, e, names[e]) for e, b in groups.items()],
        "can_lock": False,
    }
