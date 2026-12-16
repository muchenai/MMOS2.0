"""按进程复用静态 CLI 契约，不保存请求、委托或用户数据。"""

import json
from dataclasses import dataclass
from functools import cache, cached_property

from erp_server.cli import CliError
from erp_server.command_contracts import OperationSpec

from .registry import all_command_specs, domains_summary, scope_catalog, scope_presets


@dataclass(frozen=True)
class _CommandDocument:
    spec: OperationSpec

    @cached_property
    def body(self) -> str:
        # 仅为命中的命令生成 schema。缓存不可变文本，调用方获得独立的嵌套对象。
        return json.dumps(self.spec.manifest(), ensure_ascii=False, separators=(",", ":"))


@cache
def _documents() -> dict[str, _CommandDocument]:
    return {key: _CommandDocument(spec) for key, spec in all_command_specs().items()}


@cache
def _metadata() -> str:
    return json.dumps(
        {
            "contract_version": "1",
            "domains": domains_summary(),
            "scopes": scope_catalog(),
            "scope_presets": scope_presets(),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def command_manifest(*, domain: str | None = None):
    return {
        **json.loads(_metadata()),
        "commands": [
            json.loads(doc.body)
            for doc in _documents().values()
            if not domain or domain in (doc.spec.domain, doc.spec.resolved_group)
        ],
    }


def command_schema(command_id: str):
    doc = _documents().get(command_id)
    if doc is None:
        raise CliError("UNKNOWN_COMMAND", 404)
    return json.loads(doc.body)
