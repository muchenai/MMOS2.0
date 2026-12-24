"""保障 CLI：全量读 scope 独立；办理结果、月账确认、导出和补发使用会话确认。"""

from pydantic import Field

from erp_server.cli_helpers import (
    derived_uuid,
    paged_output,
    read_spec,
    strict_input_from,
    upload_spec,
    write_spec,
)
from erp_server.command_contracts import SensitivePreview

from . import schemas_coverage as s

PREFIX = "payroll.coverage."
ROOT = "/api/v1/payroll/coverage/"


def _spec(factory, name, schema, output, title, scope, **options):
    return factory(
        PREFIX + name,
        "payroll:coverage:" + scope,
        schema,
        output,
        ("GET " if factory == read_spec else "POST ") + ROOT + name,
        domain="payroll",
        group="payroll",
        title_zh=title,
        **options,
    )


class EvidenceUpload(s.CoverageSubmitIn):
    file: str = Field(min_length=1, max_length=500)


class BillUpload(s.CoverageBillImportIn):
    file: str = Field(min_length=1, max_length=500)


class IncidentUpload(s.CoverageIncidentIn):
    file: str = Field(min_length=1, max_length=500)


class CoveragePersonOptionsIn(s.CoverageKindIn):
    keyword: str = Field(default="", max_length=100)


NORMAL = {
    "generate": (s.CoverageGenerateIn, "按已预检主库事实生成保障待办"),
    "config": (s.CoverageRuleConfigIn, "保存并发布公积金或雇主责任险月度办理规则配置"),
    "profile": (s.CoverageProfileIn, "维护独立缴存档案"),
    "incident-note": (s.CoverageIncidentIn, "登记雇主责任险人员出险补充备注"),
    "request": (s.CoverageRequestIn, "申请保障变更或补缴"),
    "submit": (s.CoverageSubmitIn, "登记已提交保障待办"),
    "bill-stage": (s.CoverageBillStageIn, "登记责任险月账底稿"),
}
SESSION = {
    "receipt": (s.CoverageReceiptIn, "按已归档回执办理保障状态", "manage"),
    "bill-confirm": (s.CoverageBillConfirmIn, "确认实际缴费退费归档", "confirm"),
    "export": (s.CoverageExportIn, "受控导出增减员名单", "export"),
    "retry": (s.CoverageRetryIn, "核实原事件后补发保障预警", "manage"),
}
SPECS = (
    _spec(
        read_spec,
        "workspace",
        s.CoverageQuery,
        paged_output(s.CoverageWorkspaceOut),
        "按月查询保障档案、费用、待办及预警",
        "read",
    ),
    _spec(
        read_spec,
        "person-options",
        CoveragePersonOptionsIn,
        s.CoveragePersonOptionsOut,
        "按姓名或工号搜索保障可选员工",
        "read",
    ),
    _spec(
        read_spec,
        "precheck",
        s.CoverageKindIn,
        s.CoveragePrecheckOut,
        "预检当前生效的保障待办",
        "read",
    ),
    *(
        _spec(
            write_spec,
            name,
            strict_input_from(
                "CoverageCli" + schema.__name__,
                schema,
                extra_fields={"idempotency_key": (s.Key, ...)},
            ),
            s.CoverageResult,
            title,
            "manage",
        )
        for name, (schema, title) in NORMAL.items()
    ),
    *(
        _spec(
            write_spec,
            name,
            schema,
            s.CoverageExportOut if name == "export" else s.CoverageResult,
            title,
            scope,
            confirmation_mode="session",
            domain_idempotency_parameter="idempotency_key",
            domain_idempotency_mapping="uuid5-command-actor-key-v1",
        )
        for name, (schema, title, scope) in SESSION.items()
    ),
    _spec(
        upload_spec,
        "evidence",
        EvidenceUpload,
        s.CoverageResult,
        "上传本次办理回执",
        "manage",
        file_field="file",
        max_bytes=2 * 1024 * 1024,
    ),
    _spec(
        upload_spec,
        "bill-import",
        BillUpload,
        s.CoverageResult,
        "按已确认样板导入责任险月账",
        "manage",
        file_field="file",
        max_bytes=2 * 1024 * 1024,
    ),
    _spec(
        upload_spec,
        "incident-file",
        IncidentUpload,
        s.CoverageResult,
        "上传雇主责任险出险附件与备注留痕",
        "manage",
        file_field="file",
        max_bytes=2 * 1024 * 1024,
    ),
)
BY_ID = {spec.command_id: spec for spec in SPECS}
READS = {spec.command_id for spec in SPECS if spec.risk == "read"}
WRITES = {PREFIX + name for name in NORMAL}
UPLOADS = {PREFIX + name for name in ("evidence", "bill-import", "incident-file")}
SENSITIVE = {PREFIX + name for name in SESSION}


def _data(command_id, params):
    return BY_ID[command_id].input_schema.model_validate(params).model_dump()


def cli_read(actor, command_id, params):
    from . import services

    data = _data(command_id, params)
    if command_id == PREFIX + "person-options":
        return services.coverage.person_options(actor, **data)
    if command_id == PREFIX + "precheck":
        return services.coverage.precheck(actor, **data)
    if command_id == PREFIX + "workspace":
        out = services.coverage.workspace(actor, **data)
        nxt = data["offset"] + data["limit"]
        return {
            **out,
            "has_more": nxt < out["count"],
            "next_offset": nxt if nxt < out["count"] else None,
        }
    raise ValueError("未知保障查询")


def _run(actor, cmd, data, **options):
    from . import services

    kind = data.pop("kind")
    out = services.coverage.execute(actor, kind, cmd.removeprefix(PREFIX), **data, **options)
    return {"kind": kind, "operation_id": out["id"]}, out


def cli_write(actor, command_id, params):
    if command_id not in WRITES:
        raise ValueError("该命令不允许直接写入")
    return _run(actor, command_id, _data(command_id, params))


def cli_write_result(actor, command_id, reference):
    from . import services

    return services.coverage.result(
        actor, reference["kind"], command_id.removeprefix(PREFIX), reference["operation_id"]
    )


def cli_sensitive_preview(actor, command_id, params, *, lock=False):
    from . import services

    schema = BY_ID[command_id].input_schema.model_validate(params)
    canonical = schema.model_dump(mode="json")
    d = schema.model_dump()
    kind = d.pop("kind")
    facts = services.coverage.preview_facts(actor, kind, command_id.removeprefix(PREFIX), **d)
    return SensitivePreview(
        canonical, {"facts_digest": facts}, {"action": command_id, "kind": kind}
    )


def cli_sensitive_authorize_plan(actor, command_id, params, bindings, impact):
    from . import services

    services.coverage.authorize(actor, params["kind"], command_id.removeprefix(PREFIX))
    return {"ok": True}


def cli_sensitive_prepare(actor, command_id, params):
    return None


def cli_sensitive_execute(actor, command_id, params, *, key, prepared):
    if command_id not in SENSITIVE:
        raise ValueError("未知保障确认操作")
    return _run(
        actor,
        command_id,
        _data(command_id, params),
        idempotency_key=str(derived_uuid(command_id, actor.pk, key)),
    )


cli_sensitive_result = cli_write_result
cli_upload_result_from_reference = cli_write_result


def cli_upload_command_with_reference(
    actor, command_id, params, *, idempotency_key, operation_revision, upload, grant_id, request_id
):
    if command_id not in UPLOADS:
        raise ValueError("未知保障上传操作")
    d = _data(command_id, params)
    d.pop("file")
    return _run(
        actor,
        command_id,
        d,
        idempotency_key=str(derived_uuid(command_id, actor.pk, idempotency_key)),
        upload=upload,
    )


def cli_upload_command(actor, command_id, params, **options):
    return cli_upload_command_with_reference(actor, command_id, params, **options)[1]


def cli_upload_command_result(actor, command_id, idempotency_key):
    from . import services

    return services.coverage.upload_probe(
        actor,
        command_id.removeprefix(PREFIX),
        str(derived_uuid(command_id, actor.pk, idempotency_key)),
    )
