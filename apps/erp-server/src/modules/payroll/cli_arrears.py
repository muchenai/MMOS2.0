"""标准补发表 CLI。批次执行引用只持领域主键，重放与观察都重新授权。"""

from erp_server.cli_helpers import EmptyInput, derived_uuid, download_spec, upload_spec

from .schemas_arrears import ArrearsFileIn, ArrearsImportOut, ArrearsTemplateMeta
from .use_cases.arrears_workbook import MAX_BYTES

TEMPLATE = "payroll.arrears.template"
IMPORT = "payroll.arrears.import"
ROOT = "/api/v1/payroll/arrears/"
SPECS = (
    download_spec(
        TEMPLATE,
        "payroll:arrears:template",
        EmptyInput,
        ArrearsTemplateMeta,
        "GET " + ROOT + "template",
        domain="payroll",
        group="payroll",
        title_zh="下载标准补发表空模板与填写说明",
        max_bytes=MAX_BYTES,
    ),
    upload_spec(
        IMPORT,
        "payroll:arrears:import",
        ArrearsFileIn,
        ArrearsImportOut,
        "POST " + ROOT + "import",
        domain="payroll",
        group="payroll",
        title_zh="按人事核对的标准补发表导入月薪补发",
        file_field="file",
        max_bytes=MAX_BYTES,
    ),
)


def _service(cmd, expected):
    from . import services

    if cmd != expected:
        raise ValueError("未知补发表命令")
    return services.arrears


def cli_download_command(actor, command_id, params):
    return _service(command_id, TEMPLATE).template(actor)


def cli_upload_command_with_reference(
    actor, command_id, params, *, idempotency_key, operation_revision, upload, grant_id, request_id
):
    out = _service(command_id, IMPORT).import_file(
        actor,
        month=params["month"],
        idempotency_key=derived_uuid(command_id, actor.pk, idempotency_key),
        upload=upload,
    )
    return {"batch_id": out["batch_id"]}, out


def cli_upload_command(actor, command_id, params, **options):
    return cli_upload_command_with_reference(actor, command_id, params, **options)[1]


def cli_upload_command_result(actor, command_id, idempotency_key):
    return _service(command_id, IMPORT).probe(
        actor, derived_uuid(command_id, actor.pk, idempotency_key)
    )


def cli_upload_result_from_reference(actor, command_id, reference):
    return _service(command_id, IMPORT).receipt(actor, reference["batch_id"])
