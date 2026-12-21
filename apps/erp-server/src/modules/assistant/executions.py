"""CLI 写入的幂等回执与跨事务执行互斥。"""

import hashlib
import json
import re
from contextlib import ExitStack, contextmanager

from django.db import OperationalError, connection, transaction

from erp_server.cli import CliError
from modules.audit.services import cli_audit_context

from .models import CommandExecution
from .registry import domain_adapter_for_spec


def validate_key(key):
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", key):
        raise CliError("INVALID_IDEMPOTENCY_KEY", 422)
    return key


def current_result(actor, spec, execution):
    if execution.result_reference is None:
        raise CliError("EXECUTION_OUTCOME_UNKNOWN", 503)
    if spec.confirmation_mode == "session":
        adapter = domain_adapter_for_spec(spec, required_method="cli_sensitive_result")
        result = adapter.cli_sensitive_result(actor, spec.command_id, execution.result_reference)
    elif spec.transport == "multipart":
        adapter = domain_adapter_for_spec(spec, required_method="cli_upload_result_from_reference")
        result = adapter.cli_upload_result_from_reference(
            actor, spec.command_id, execution.result_reference
        )
    else:
        adapter = domain_adapter_for_spec(spec, required_method="cli_write_result")
        result = adapter.cli_write_result(actor, spec.command_id, execution.result_reference)
    return spec.output_schema.model_validate(result).model_dump(mode="json")


def check_domain_idempotency_match(spec, arguments, key):
    idem_param = spec.domain_idempotency_parameter
    if (
        idem_param
        and spec.domain_idempotency_mapping == "identity"
        and idem_param in arguments
        and str(arguments[idem_param]) != key
    ):
        raise CliError("IDEMPOTENCY_KEY_MISMATCH", 422)
    if "idempotency_key" in arguments and str(arguments["idempotency_key"]) != key:
        raise CliError("IDEMPOTENCY_KEY_MISMATCH", 422)


def _digest(spec, canonical_params, **extra):
    return hashlib.sha256(
        json.dumps(
            {
                "command": spec.command_id,
                "revision": spec.operation_revision,
                "params": canonical_params,
                **extra,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
    ).hexdigest()


@contextmanager
def _session_lock(identity):
    # 会话锁只互斥同一回执或计划。外部 I/O 期间数据库事务已提交，进程断开即释放锁。
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", [identity])
        if not cursor.fetchone()[0]:
            raise CliError("EXECUTION_OUTCOME_UNKNOWN", 503)
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", [identity])


@contextmanager
def command_receipt(request, spec, key, digest, *, staged=False, plan=None, before_prepare=None):
    """普通命令与回执一起提交。需要分段的命令先持久化摘要，再交给领域服务。"""
    try:
        with ExitStack() as locks:
            with transaction.atomic(durable=staged):
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL lock_timeout = '5s'")
                execution, _ = CommandExecution.objects.select_for_update().get_or_create(
                    actor=request.auth.actor,
                    command_id=spec.command_id,
                    idempotency_key=key,
                    defaults={
                        "grant_id": request.auth.pk,
                        "operation_revision": spec.operation_revision,
                        "digest": digest,
                        "result_reference": None,
                    },
                )
                if execution.digest != digest:
                    raise CliError("IDEMPOTENCY_CONFLICT", 409)
                if execution.result_reference is None and staged:
                    locks.enter_context(_session_lock(f"assistant.execution:{execution.pk}"))
                    if plan is not None:
                        locks.enter_context(_session_lock(f"assistant.plan:{plan.pk}"))
                        before_prepare()
                if not staged:
                    yield execution
                    return
            yield execution
    except OperationalError as error:
        if getattr(error.__cause__, "sqlstate", None) in {"55P03", "57014", "40P01"}:
            raise CliError("EXECUTION_OUTCOME_UNKNOWN", 503) from None
        raise


def execution_audit(request, execution):
    return cli_audit_context(
        request_id=request.request_id,
        command_id=execution.command_id,
        execution_id=execution.pk,
        grant_id=request.auth.pk,
    )


def publish_result(execution, spec, reference, result):
    if reference is None:
        raise ValueError("成功回执不能缺少领域引用")
    output = spec.output_schema.model_validate(result).model_dump(mode="json")
    execution.result_reference = reference
    execution.save(update_fields=["result_reference"])
    return output


def execute(request, spec, arguments, canonical_params, key):
    key = validate_key(key)
    check_domain_idempotency_match(spec, arguments, key)
    adapter = domain_adapter_for_spec(spec, required_method="cli_write")
    output_save = spec.command_id == "output.config.save"
    staged = (
        output_save
        or spec.command_id
        in {
            "payroll.subsidies.special.sync",
            "hr.contract-templates.update",
            "hr.contract-signing-entities.verify",
            "hr.contract-batches.dispatch",
            "hr.contracts.claim-external-fadada",
            "hr.contracts.signing-url",
            "hr.contract-scenarios.cross-company-resign.dispatch",
            "hr.contract-scenarios.historical-backfill",
            "hr.contract-scenarios.social-security-confirmations.create",
            "hr.certificate-templates.update",
            "hr.certificate-batches.dispatch",
            "hr.certificate-records.resignation-trigger",
            "hr.certificate-records.retry-delivery",
        }
        or (
            spec.command_id == "project.startup.submit-documents"
            and arguments.get("output") is not None
        )
    )
    with command_receipt(request, spec, key, _digest(spec, canonical_params), staged=staged) as row:
        if row.result_reference is not None:
            return current_result(request.auth.actor, spec, row)
        with execution_audit(request, row):
            if output_save:
                # 产出配置的版本更新和回执必须在同一发布事务内提交。
                _, output = adapter.cli_write(
                    request.auth.actor,
                    spec.command_id,
                    arguments,
                    on_publish=lambda reference, result: publish_result(
                        row, spec, reference, result
                    ),
                )
                if row.result_reference is None:
                    raise CliError("EXECUTION_OUTCOME_UNKNOWN", 503)
                return output
            reference, result = adapter.cli_write(request.auth.actor, spec.command_id, arguments)
            # 启动资料自带与资料一同提交的领域幂等键，短暂中断后可恢复投影。
            return publish_result(row, spec, reference, result)


def _upload_fingerprint(upload):
    if upload is None:
        return {"present": False, "size": 0, "sha256": ""}
    hasher = hashlib.sha256()
    size = 0
    if hasattr(upload, "seek"):
        upload.seek(0)
    chunks = upload.chunks() if hasattr(upload, "chunks") else [upload.read()]
    for chunk in chunks:
        if isinstance(chunk, str):
            chunk = chunk.encode()
        size += len(chunk)
        hasher.update(chunk)
    if hasattr(upload, "seek"):
        upload.seek(0)
    return {
        "present": True,
        "name": getattr(upload, "name", "") or "",
        "size": size,
        "sha256": hasher.hexdigest(),
    }


def execute_upload(request, spec, arguments, canonical_params, key, upload):
    key = validate_key(key)
    check_domain_idempotency_match(spec, arguments, key)
    adapter = domain_adapter_for_spec(spec, required_method="cli_upload_command_with_reference")
    digest = _digest(spec, canonical_params, upload=_upload_fingerprint(upload))
    staged = spec.command_id in {
        "payroll.position-cost.import.upload",
        "payroll.social-security.tasks.complete",
        "hr.contract-templates.create",
        "hr.contract-templates.versions.upload",
        "hr.certificate-baseplates.create",
        "hr.certificate-templates.create",
        "hr.certificate-templates.versions.upload",
        "hr.school-documents.create",
        "hr.school-documents.seal",
    }
    with command_receipt(request, spec, key, digest, staged=staged) as row:
        if row.result_reference is not None:
            return current_result(request.auth.actor, spec, row)
        with execution_audit(request, row):
            reference, result = adapter.cli_upload_command_with_reference(
                request.auth.actor,
                spec.command_id,
                arguments,
                idempotency_key=key,
                operation_revision=spec.operation_revision,
                upload=upload,
                grant_id=request.auth.pk,
                request_id=request.request_id,
            )
            return publish_result(row, spec, reference, result)


def lookup(request, spec, key):
    validate_key(key)
    execution = CommandExecution.objects.filter(
        actor=request.auth.actor,
        command_id=spec.command_id,
        idempotency_key=key,
    ).first()
    if execution is None:
        return {"status": "NOT_OBSERVED"}
    if execution.result_reference is None:
        return {"status": "PENDING", "execution_id": str(execution.pk)}
    return {
        "status": "SUCCEEDED",
        "execution_id": str(execution.pk),
        "result": current_result(request.auth.actor, spec, execution),
    }
