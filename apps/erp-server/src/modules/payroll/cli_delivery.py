"""薪资各子域共享一个 CLI 域，所有命令回到各自公开服务；不扩大旧委托的授权范围。"""

from . import cli as legacy
from . import (
    cli_arrears,
    cli_closing,
    cli_commissions,
    cli_coverage,
    cli_filings,
    cli_funding,
    cli_payslips,
)

FEATURES = (
    cli_arrears,
    cli_closing,
    cli_commissions,
    cli_coverage,
    cli_funding,
    cli_payslips,
    cli_filings,
)
OWNERS = {s.command_id: mod for mod in FEATURES for s in mod.SPECS}


def cli_operations():
    return legacy.cli_operations() + tuple(s for mod in FEATURES for s in mod.SPECS)


def _fn(cmd, name):
    return getattr(OWNERS.get(cmd, legacy), name)


def cli_read(actor, cmd, params):
    return _fn(cmd, "cli_read")(actor, cmd, params)


def cli_write(actor, cmd, params):
    return _fn(cmd, "cli_write")(actor, cmd, params)


def cli_write_result(actor, cmd, reference):
    return _fn(cmd, "cli_write_result")(actor, cmd, reference)


def cli_sensitive_preview(actor, cmd, params, *, lock=False):
    return _fn(cmd, "cli_sensitive_preview")(actor, cmd, params, lock=lock)


def cli_sensitive_authorize_plan(actor, cmd, params, bindings, impact):
    return _fn(cmd, "cli_sensitive_authorize_plan")(actor, cmd, params, bindings, impact)


def cli_sensitive_prepare(actor, cmd, params):
    fn = getattr(OWNERS.get(cmd, legacy), "cli_sensitive_prepare", None)
    return fn(actor, cmd, params) if fn else None


def cli_sensitive_execute(actor, cmd, params, *, key, prepared):
    return _fn(cmd, "cli_sensitive_execute")(actor, cmd, params, key=key, prepared=prepared)


def cli_sensitive_result(actor, cmd, reference):
    return _fn(cmd, "cli_sensitive_result")(actor, cmd, reference)


def cli_upload_command(actor, cmd, params, **kwargs):
    return _fn(cmd, "cli_upload_command")(actor, cmd, params, **kwargs)


def cli_upload_command_result(actor, cmd, idempotency_key):
    return _fn(cmd, "cli_upload_command_result")(actor, cmd, idempotency_key)


def cli_upload_command_with_reference(actor, cmd, params, **kwargs):
    return _fn(cmd, "cli_upload_command_with_reference")(actor, cmd, params, **kwargs)


def cli_upload_result_from_reference(actor, cmd, ref):
    return _fn(cmd, "cli_upload_result_from_reference")(actor, cmd, ref)


def cli_download_command(actor, cmd, params):
    return _fn(cmd, "cli_download_command")(actor, cmd, params)
