"""Immutable operation metadata, without domain state."""

from dataclasses import dataclass
from typing import Any

DOMAIN_CATALOG: tuple[dict[str, Any], ...] = (
    {"domain": "annotation", "label": "项目经营与财务", "order": 10},
    {"domain": "approval", "label": "审批待办与治理", "order": 20},
    {"domain": "organization", "label": "组织架构与日历", "order": 30},
    {"domain": "payroll", "label": "职位成本与薪资", "order": 40},
    {"domain": "hr", "label": "人事管理", "order": 50},
    {"domain": "integration", "label": "文件与外部集成", "order": 60},
    {"domain": "iam", "label": "权限与账号治理", "order": 70},
    {"domain": "audit", "label": "安全审计", "order": 80},
)

GROUP_CATALOG: tuple[dict[str, Any], ...] = (
    {"group": "project", "domain": "annotation", "label": "项目经营", "order": 10},
    {"group": "execution", "domain": "annotation", "label": "项目执行与调配", "order": 15},
    {"group": "output", "domain": "annotation", "label": "产出收集", "order": 20},
    {"group": "attendance", "domain": "annotation", "label": "出勤与兼职结算", "order": 25},
    {"group": "operating", "domain": "annotation", "label": "经营看板与核算", "order": 30},
    {"group": "settlement", "domain": "annotation", "label": "结算与财务", "order": 35},
    {"group": "customer", "domain": "annotation", "label": "客户管理", "order": 40},
    {"group": "approval", "domain": "approval", "label": "审批待办", "order": 45},
    {"group": "organization", "domain": "organization", "label": "组织架构", "order": 50},
    {"group": "payroll", "domain": "payroll", "label": "职位成本与薪资", "order": 55},
    {"group": "hr", "domain": "hr", "label": "人事管理", "order": 60},
    {"group": "file", "domain": "integration", "label": "受控文件", "order": 65},
    {"group": "integration", "domain": "integration", "label": "外部集成与飞书", "order": 70},
    {"group": "iam", "domain": "iam", "label": "权限与账号", "order": 75},
    {"group": "audit", "domain": "audit", "label": "安全审计", "order": 80},
)

DOMAIN_BY_KEY = {item["domain"]: item for item in DOMAIN_CATALOG}
GROUP_BY_KEY = {item["group"]: item for item in GROUP_CATALOG}

SCOPE_LABELS: dict[str, str] = {
    "requirement:unpublish": "下架需求",
    "application:direct-initiate": "直接立项",
    "project:reassign": "改派项目经理",
    "trial:result": "登记试标结果",
    "settlement:billing-request:complete-zero": "完成单项零额开票",
    "project:delivery:pause": "暂停项目",
    "project:delivery:resume": "恢复项目",
    "project:delivery:confirm-operating": "确认项目运营",
    "settlement:receipt:create": "旧回款登记（已停用）",
    "settlement:receipt:allocate": "旧回款分配（已停用）",
    "settlement:receipt:reverse": "回款冲销（未开放）",
    "settlement:allocation:reverse": "分配冲销（未开放）",
    "settlement:invoice:create": "创建旧版项目发票",
    "settlement:group-invoice:create": "创建验收组发票",
    "settlement:invoice:reverse": "冲销发票",
    "settlement:invoice:register-receipt": "登记累计回款",
    "settlement:income:create": "登记实际收入",
    "settlement:income:allocate": "追加收入分配",
    "settlement:group:complete-zero": "完成全组零额开票",
    "approval:application:approve": "通过立项审批",
    "approval:application:return": "退回立项审批",
    "approval:quotation:approve": "通过报价审批",
    "approval:quotation:return": "退回报价审批",
    "approval:acceptance:approve": "通过验收审批",
    "approval:acceptance:return": "退回验收审批",
    "file:write": "上传项目受控文件",
    "requirement:write": "创建和修改需求、承接需求",
    "requirement:submit": "提交需求",
    "application:write": "修改和撤回立项申请",
    "application:submit": "提交立项申请",
    "quotation:write": "创建和修改报价",
    "quotation:submit": "提交报价",
    "acceptance:write": "创建、修改和撤回验收",
    "acceptance:submit": "提交验收",
    "project:write": "修改项目基础资料和进展",
    "project:read": "读取项目",
    "quotation:read": "读取报价",
    "requirement:read": "读取需求",
    "application:read": "读取立项申请",
    "trial:read": "读取试标",
    "acceptance:read": "读取验收",
    "settlement:read": "读取结算",
    "approval:read": "读取审批待办",
    "file:read": "下载受控文件",
}


def infer_group(command_id: str, domain: str) -> str:
    prefix = command_id.split(".", 1)[0]
    if domain == "annotation":
        if prefix in {"settlement", "finance", "billing-application", "cash", "bank", "expense"}:
            return "settlement"
        if prefix in {"customer", "customer-company", "customer-contact", "customer-visit"}:
            return "customer"
        if prefix in {"output"}:
            return "output"
        if prefix in {"attendance", "part-time-settlement"}:
            return "attendance"
        if prefix in {"operating"}:
            return "operating"
        if prefix in {
            "subproject",
            "scheduling",
            "external-person",
            "incentive",
            "notification",
            "reminder",
        }:
            return "execution"
        return "project"
    if domain == "integration":
        return "file" if prefix == "file" else "integration"
    return domain if domain in GROUP_BY_KEY else "project"


def resolve_scope_label(scope: str, explicit_label: str = "") -> str:
    if explicit_label:
        return explicit_label
    return SCOPE_LABELS.get(scope, scope)


@dataclass(frozen=True)
class OperationSpec:
    command_id: str
    cli_path: tuple[str, ...]
    scope: str
    input_schema: Any
    output_schema: Any
    http_reference: str
    domain: str = "annotation"
    group: str = ""
    title_zh: str = ""
    operation_revision: str = "1"
    pagination_mode: str = "none"
    risk: str = "read"
    idempotency_mode: str = "none"
    idempotency_key_schema: dict[str, Any] | None = None
    domain_idempotency_parameter: str | None = None
    transport: str = "json"
    availability: str = "available"
    reason_code: str | None = None
    reason: str | None = None
    confirmation_mode: str = "none"
    domain_idempotency_mapping: str = "identity"
    async_mode: str = "sync"
    binary_spec: dict[str, Any] | None = None

    @property
    def resolved_group(self) -> str:
        return self.group or infer_group(self.command_id, self.domain)

    @property
    def resolved_title(self) -> str:
        return self.title_zh or resolve_scope_label(self.scope)

    def manifest(self):
        return {
            "command_id": self.command_id,
            **({"transport": self.transport} if self.transport != "json" else {}),
            "cli_path": list(self.cli_path),
            "domain": self.domain,
            "group": self.resolved_group,
            "title_zh": self.resolved_title,
            "scope": self.scope,
            "risk": self.risk,
            "availability": self.availability,
            "reason_code": self.reason_code,
            "reason": self.reason,
            "operation_revision": self.operation_revision,
            "minimum_protocol_version": "1",
            "input_schema": self.input_schema.model_json_schema(),
            "output_schema": self.output_schema.model_json_schema(),
            "http_reference": self.http_reference,
            "idempotency_mode": self.idempotency_mode,
            "idempotency_key_schema": self.idempotency_key_schema,
            "domain_idempotency_key": {
                "parameter": self.domain_idempotency_parameter,
                "mapping": self.domain_idempotency_mapping,
                "must_match": True,
            }
            if self.domain_idempotency_parameter
            else None,
            "confirmation_mode": self.confirmation_mode,
            "audit_action": "cli_command",
            "pagination_mode": self.pagination_mode,
            **({"async_mode": self.async_mode} if self.async_mode != "sync" else {}),
            **({"binary_spec": self.binary_spec} if self.binary_spec is not None else {}),
        }


@dataclass(frozen=True)
class SensitivePreview:
    canonical_params: dict
    bindings: dict
    impact: dict
