"""批量通过先校验全部输入，再按项目、批次顺序逐条加锁和提交。"""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Prefetch
from django.http import Http404
from ninja.errors import HttpError, ValidationError

from erp_server.business import validated
from modules.approval.services import business_task_ids

from ..acceptance_schemas import AcceptanceBatchApprove, AcceptanceBatchPreview
from ..models.acceptance import AcceptanceEvent, AcceptanceStatus
from .acceptance_eligibility import REV7_CREATION_STATES
from .acceptance_tax import review_tax, tax_intent_hashes
from .acceptance_v2 import (
    REVIEW_HANDLED,
    REVIEW_STALE,
    REVIEW_TASK_MISMATCH,
    _actor,
    _locked,
    apply_locked_review,
    review_period,
    validate_review_state,
)
from .acceptances import _readable_batches
from .project_read_authorization import ProjectReadAuthorization
from .quotations import fingerprint
from .settlement_access import operation_rows


def _result(pk, status, message):
    return {"acceptance_id": pk, "status": status, "message": message}


def _conflict(pk, error):
    message = str(error)
    status = {
        REVIEW_HANDLED: "ALREADY_HANDLED",
        REVIEW_STALE: "STALE",
        REVIEW_TASK_MISMATCH: "STALE",
    }.get(message, "CONFLICT")
    return _result(pk, status, message)


def _project(batch):
    return {"project_id": batch.project_id, "project_name": batch.project.project_name}


def _error(index, field, message):
    return {"loc": ["body", "payload", "items", index, field], "msg": message}


def _check_items(actor, items, *, submitting):
    ids = set()
    for i, item in enumerate(items):
        if item["acceptance_id"] in ids:
            raise ValidationError([_error(i, "acceptance_id", "同一验收批次不能重复勾选")])
        ids.add(item["acceptance_id"])

    authorization = ProjectReadAuthorization(actor)
    try:
        rows = operation_rows(
            actor,
            _readable_batches(actor, authorization),
            "annotation.approve_acceptance",
            "project__pm_id",
            authorization=authorization,
        )
    except PermissionDenied:
        batches = {}
    else:
        batches = (
            rows.filter(
                pk__in=ids,
                workflow_version=2,
                project__flow_revision__gte=7,
                project__status__in=REV7_CREATION_STATES | {"CLOSED"},
            )
            .select_related("project")
            .prefetch_related(
                Prefetch(
                    "events",
                    queryset=AcceptanceEvent.objects.filter(action="SUBMIT").only(
                        "batch_id", "action", "recorded_by_id"
                    ),
                )
            )
            .in_bulk()
        )
    tasks = business_task_ids(approval_type="PROJECT_ACCEPTANCE", object_ids=list(batches))
    results = {}
    errors = []
    for i, item in enumerate(items):
        pk = item["acceptance_id"]
        batch = batches.get(pk)
        if not batch:
            results[pk] = _result(pk, "FORBIDDEN", "无权审核该批次")
            continue
        try:
            validate_review_state(
                actor, batch, item, current_task_id=tasks.get(pk), task_id=item["task_id"]
            )
        except PermissionDenied:
            results[pk] = _result(pk, "SELF_SUBMITTED", "不能审核本人提交的验收")
        except HttpError as exc:
            results[pk] = _conflict(pk, exc)
        else:
            results[pk] = _result(pk, "READY", "可审核")
            if not submitting:
                continue
            for field, validate in (("period_end", review_period), ("tax_amount", review_tax)):
                try:
                    validate(batch, item)
                except HttpError as exc:
                    errors.append(_error(i, field, str(exc)))
    if errors:
        raise ValidationError(errors)
    return batches, results


def acceptance_batch_preview(actor, data):
    actor = _actor(actor)
    items = validated(AcceptanceBatchPreview, data)["items"]
    batches, results = _check_items(actor, items, submitting=False)
    projects = {}
    for pk, result in results.items():
        if result["status"] == "READY":
            batch = batches[pk]
            if batch.is_final and batch.project.status != "CLOSED":
                projects[batch.project_id] = _project(batch)
    return {"items": list(results.values()), "projects_to_close": list(projects.values())}


@transaction.atomic
def _approve_one(actor, item, key):
    pk = item["acceptance_id"]
    batch = _locked(actor, pk, item["version"], review=True, operation="approve_acceptance")
    # 在批次锁内核对历史回执，重试时不重复开票、结束项目或写审计。
    request_key = fingerprint(f"{key}:a:{pk}")
    hashes = tax_intent_hashes(item)
    if batch.status == AcceptanceStatus.ACCEPTED:
        previous = batch.events.filter(
            action="APPROVE", recorded_by=actor, after__request_key=request_key
        ).first()
        if not previous:
            raise HttpError(409, REVIEW_HANDLED)
        if previous.after["request_hash"] not in hashes:
            raise HttpError(409, "请求标识已用于其他审核内容")
        return _project(batch) if previous.after["closed_project"] else None
    closed = apply_locked_review(
        actor,
        batch,
        {**item, "approve": True},
        task_id=item["task_id"],
        receipt={"request_key": request_key, "request_hash": hashes[0]},
    )
    return _project(batch) if closed else None


def acceptance_batch_approve(actor, data):
    actor = _actor(actor)
    payload = validated(AcceptanceBatchApprove, data)
    items = payload["items"]
    batches, results = _check_items(actor, items, submitting=True)
    by_id = {item["acceptance_id"]: item for item in items}
    projects = {}
    success = 0
    for batch in sorted(batches.values(), key=lambda row: (row.project_id, row.pk)):
        pk = batch.pk
        replay = batch.status == AcceptanceStatus.ACCEPTED and batch.approved_by_id == actor.pk
        if results[pk]["status"] != "READY" and not replay:
            continue
        try:
            project = _approve_one(actor, by_id[pk], payload["idempotency_key"])
        except (PermissionDenied, Http404):
            results[pk] = _result(pk, "FORBIDDEN", "无权审核该批次")
        except HttpError as exc:
            results[pk] = _conflict(pk, exc)
        else:
            results[pk] = _result(pk, "APPROVED", "已通过")
            success += 1
            if project:
                projects[project["project_id"]] = project
    return {
        "items": list(results.values()),
        "success_count": success,
        "failure_count": len(items) - success,
        "closed_projects": list(projects.values()),
    }
