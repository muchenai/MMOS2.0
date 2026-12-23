"""保障公开服务接口。API、CLI 与定时任务使用同一实现。"""

from functools import partial

from ninja.errors import HttpError

from erp_server.business import validated

from . import schemas_coverage as s
from .models.benefit_coverage import CoverageBill, CoverageEvidence, CoverageTask
from .use_cases.coverage_bills import (
    confirm_bill,
    confirmed_employer_liability_amounts,
    estimated_employer_liability_amounts,
    stage_bill,
)
from .use_cases.coverage_common import (
    authorize,
    month_start,
    operation,
    replay,
    save_rule_config,
    signature,
)
from .use_cases.coverage_notices import deliver_notice, retry_notice, scan
from .use_cases.coverage_read import export_data, export_meta, person_options, workspace
from .use_cases.coverage_tasks import (
    archive_evidence,
    generate,
    manual_request,
    precheck,
    read_upload,
    receipt,
    save_incident,
    save_profile,
    stage_evidence,
    submit,
)
from .use_cases.statutory_batches_read import confirmed_employer_fund_for_people

ACTIONS = {
    "generate": (s.CoverageGenerateIn, generate),
    "config": (s.CoverageRuleConfigIn, save_rule_config),
    "profile": (s.CoverageProfileIn, save_profile),
    "incident-note": (s.CoverageIncidentIn, save_incident),
    "incident-file": (s.CoverageIncidentIn, save_incident),
    "request": (s.CoverageRequestIn, manual_request),
    "submit": (s.CoverageSubmitIn, submit),
    "receipt": (s.CoverageReceiptIn, receipt),
    "evidence": (s.CoverageSubmitIn, stage_evidence),
    "bill-stage": (s.CoverageBillStageIn, stage_bill),
    "bill-import": (s.CoverageBillImportIn, stage_bill),
    "bill-confirm": (s.CoverageBillConfirmIn, confirm_bill),
    "export": (s.CoverageExportIn, export_meta),
    "retry": (s.CoverageRetryIn, retry_notice),
}


def execute(actor, kind, command, *, idempotency_key, upload=None, **params):
    action = command
    authorize(actor, kind, action)
    if action not in ACTIONS:
        raise HttpError(422, "未知保障操作")
    schema, handler = ACTIONS[action]
    params = validated(schema, {"kind": kind, **params})
    params.pop("kind")
    payload = dict(params)
    if action in ("evidence", "bill-import", "incident-file"):
        body, fp = read_upload(upload)
        payload["fingerprint"] = fp
        params.update(body=body, fingerprint=fp)
        if action == "bill-import":
            params["filename"] = "bill." + str(upload.name).rsplit(".", 1)[-1].lower()
            payload["format"] = params["filename"]
        elif action == "incident-file":
            params["filename"] = str(getattr(upload, "name", "") or "incident.bin")[:200]
            payload["filename"] = params["filename"]
    fn = partial(handler, kind=kind, **params)
    result = operation(actor, kind, action, idempotency_key, payload, fn)
    return export_result(result) if action == "export" else result


def export_result(result):
    text, fp, _ = export_data(
        result["kind"] if "kind" in result else result["export_kind"],
        month_start(result["month"]),
        result["entity_id"],
        result.get("round"),
    )
    if fp != result["fingerprint"]:
        raise HttpError(409, "名单已变化，请重新发起受控导出，不回放过期文件")
    return {**result, "content": text}


def result(actor, kind, action, operation_id):
    r = replay(actor, kind, action, operation_id)
    return export_result(r) if action == "export" else r


def preview_facts(actor, kind, action, **params):
    authorize(actor, kind, action)
    if action == "receipt":
        t = CoverageTask.objects.filter(
            profile__kind=kind,
            pk=params["task_id"],
            status="SUBMITTED",
            version=params["expected_version"],
        ).first()
        if (
            not t
            or not CoverageEvidence.objects.filter(
                pk=params["evidence_id"],
                task=t,
                task_version=t.version,
                archive_state="READY",
                outcome="",
            ).exists()
        ):
            raise HttpError(409, "本次提交缺少已归档回执或版本已变化")
        return signature([t.pk, t.version, t.profile.version, params["evidence_id"]])
    if action == "bill-confirm":
        b = CoverageBill.objects.filter(
            pk=params["bill_id"], version=params["expected_version"], status="REVIEW"
        ).first()
        if not b:
            raise HttpError(409, "账单版本或状态不符")
        return signature([b.pk, b.version, b.source_digest, b.roster_digest])
    if action == "export":
        return export_data(
            kind, month_start(params["month"]), params["entity_id"], params.get("round")
        )[1]
    if action == "retry":
        return signature(params)
    raise HttpError(422, "非确认会话操作")


def upload_probe(actor, command, key):
    from django.core.exceptions import PermissionDenied

    from .models.benefit_coverage import CoverageOperation

    eligible = []
    for kind in (
        ("LIABILITY",) if command in ("bill-import", "incident-file") else ("FUND", "LIABILITY")
    ):
        try:
            authorize(actor, kind, command)
            eligible.append(kind)
        except PermissionDenied:
            continue
    if not eligible:
        raise PermissionDenied
    old = CoverageOperation.objects.filter(
        actor=actor, kind__in=eligible, action=command, key_digest=signature(key)
    ).first()
    return (
        {"status": "SUCCEEDED", "result": {"id": old.pk, **old.result}}
        if old
        else {"status": "NOT_OBSERVED"}
    )


__all__ = [
    "upload_probe",
    "archive_evidence",
    "authorize",
    "confirmed_employer_fund_for_people",
    "confirmed_employer_liability_amounts",
    "estimated_employer_liability_amounts",
    "deliver_notice",
    "execute",
    "person_options",
    "precheck",
    "preview_facts",
    "result",
    "scan",
    "workspace",
]
