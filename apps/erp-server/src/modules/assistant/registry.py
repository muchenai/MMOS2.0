"""Declarative multi-domain CLI operation registry.

Assistant only imports public domain `services` modules and never touches
other modules' models, use_cases, or internal adapters directly.
"""

import re
from importlib import import_module

from erp_server.cli import CliError
from erp_server.command_contracts import (
    DOMAIN_BY_KEY,
    DOMAIN_CATALOG,
    GROUP_BY_KEY,
    GROUP_CATALOG,
    SCOPE_LABELS,
    OperationSpec,
    resolve_scope_label,
)

DOMAIN_SERVICE_MODULES: tuple[tuple[str, str], ...] = (
    ("annotation", "modules.annotation.services"),
    ("approval", "modules.approval.services"),
    ("organization", "modules.organization.services"),
    ("payroll", "modules.payroll.services"),
    ("hr", "modules.hr.services"),
    ("integration", "modules.integration.services"),
    ("iam", "modules.iam.services"),
    ("audit", "modules.audit.services"),
)

VALID_TRANSPORTS = frozenset({"json", "multipart", "download", "export"})
VALID_ASYNC_MODES = frozenset({"sync", "job"})
RESTRICTED_READ_SCOPES = frozenset(
    {
        "requirement:ocr",
        "project:personnel:education-attachment:read",
        "part-time-settlement:identity:read",
        "bank-import:source:read",
        "hr:bank-account:read",
        "hr:onboarding-material:sensitive:read",
        "hr:candidate:attachment:read",
        "hr:person:attachment:read",
        "hr:contract:original:read",
        "hr:contract-batch:read",
        "hr:contract-scenario:read",
        "hr:certificate-template:read",
        "hr:certificate-dispatch:read",
        "hr:school-document:read",
        "hr:renewal:original:read",
        "integration:finance-approval:attachment:read",
        "integration:project-incentive:attachment:read",
        "iam:authorization:preview",
        "payroll:entity:read",
        "payroll:profile:read",
        "payroll:bank-card:read",
        "audit:operations:read",
        "audit:operations:export",
        "payroll:audit:read",
        "payroll:closing:read",
        "payroll:profit-commissions:read",
        "payroll:profit-commissions:export",
        "payroll:profit-commissions:template",
        "payroll:funding:read",
        "payroll:coverage:read",
        "payroll:payslips:read",
        "payroll:payslips:summary",
        "payroll:payslips:reconcile-read",
        "payroll:payslips:export-read",
        "payroll:settlement:export-read",
        "payroll:tax-filings:read",
        "payroll:tax-filings:download",
        "payroll:arrears:template",
        "payroll:monthly-trial:read",
        "payroll:statutory:read",
        "payroll:attendance-fusion:read",
        "payroll:subsidies:read",
        "payroll:commissions:read",
        "payroll:social-security:read",
        "payroll:cost-grade-center:sensitive:read",
    }
)

# Explicit, audited non-business / system / callback / test-stub / protocol-alias exclusions
GLOBAL_EXCLUDED_ENDPOINTS = frozenset(
    {
        # System root & health
        "GET /api/v1/",
        "GET /api/v1/health",
        # Auth / OAuth / browser session login/logout (not CLI business commands)
        "GET /api/v1/iam/session",
        # Session-bound inline thumbnail. CLI delegates cannot download a user's portrait.
        "GET /api/v1/iam/avatar/{_}",
        "GET /api/v1/iam/feishu/login",
        "GET /api/v1/iam/feishu/callback",
        "POST /api/v1/iam/logout",
        # External signed webhooks / card callbacks
        "POST /api/v1/integrations/fadada/sign-task-events",
        "POST /api/v1/integrations/feishu/approval/events",
        "POST /api/v1/integrations/feishu/renewal/card",
        # Raw upload & CLI-self file cleanup (handled via dedicated /assistant/files/* & /cli/files)
        "POST /api/v1/integrations/files",
        "GET /api/v1/integrations/cli-files",
        "POST /api/v1/integrations/cli-files/{_}/confirm",
        # Dev/test/simulation stubs
        "GET /api/v1/annotation-projects/attendance/test-clock",
        "PUT /api/v1/annotation-projects/attendance/test-clock",
        "POST /api/v1/annotation-projects/attendance/test-clock/reset",
        "POST /api/v1/hr/onboarding-samples/{_}/simulate",
        "POST /api/v1/hr/onboarding-samples/{_}/contract-launch",
        "POST /api/v1/hr/onboarding-samples/{_}/contract-receipt",
        "GET /api/v1/integrations/feishu/outing-approvals/test-requests",
        "POST /api/v1/integrations/feishu/outing-approvals/test-requests",
        "POST /api/v1/integrations/feishu/outing-approvals/test-requests/preview",
        "POST /api/v1/integrations/feishu/outing-approvals/test-requests/{_}/refresh",
        # Unauthenticated public trainee checkout OAuth/session routes
        "GET /api/v1/hr/training-checkout/session",
        "GET /api/v1/hr/training-checkout/oauth/start",
        "GET /api/v1/hr/training-checkout/oauth/callback",
        "POST /api/v1/hr/training-checkout",
        "PUT /api/v1/hr/training-checkout",
        "POST /api/v1/hr/training-checkout/reset",
        # Project review routes mapped to fixed typed approval.*.{approve,return} commands
        "POST /api/v1/annotation-projects/acceptances/{_}/review",
        "POST /api/v1/annotation-projects/applications/{_}/review",
        "POST /api/v1/annotation-projects/attendance/month-changes/{_}/review",
        "POST /api/v1/annotation-projects/output-sync-requests/{_}/review",
        "POST /api/v1/annotation-projects/quotation-amendments/{_}/review",
        "POST /api/v1/annotation-projects/quotations/{_}/review",
        "POST /api/v1/annotation-projects/subprojects/applications/{_}/review",
        # Retired M3 settlement receipt endpoints (already represented as not_enabled contracts)
        "POST /api/v1/annotation-projects/settlement/receipts",
        "POST /api/v1/annotation-projects/settlement/receipts/{_}/allocate",
        "POST /api/v1/annotation-projects/settlement/receipts/{_}/reverse",
        "POST /api/v1/annotation-projects/settlement/allocations/{_}/reverse",
    }
)


def domain_services() -> dict[str, object]:
    return {domain: import_module(module_path) for domain, module_path in DOMAIN_SERVICE_MODULES}


def get_domain_service(domain: str):
    for key, module_path in DOMAIN_SERVICE_MODULES:
        if key == domain:
            return import_module(module_path)
    raise CliError("COMMAND_NOT_ENABLED", 409)


def all_command_specs() -> dict[str, OperationSpec]:
    specs: dict[str, OperationSpec] = {}
    for domain, service in domain_services().items():
        provider = getattr(service, "cli_operations", None)
        if provider is None:
            continue
        for spec in provider():
            if spec.domain != domain:
                raise RuntimeError(
                    f"CLI spec {spec.command_id} declares domain={spec.domain!r} "
                    f"but was exported by {domain!r}"
                )
            if spec.command_id in specs:
                raise RuntimeError(f"Duplicate CLI command_id registered: {spec.command_id}")
            specs[spec.command_id] = spec
    return specs


def domain_adapter_for_spec(spec: OperationSpec, *, required_method: str | None = None):
    service = get_domain_service(spec.domain)
    if required_method and not callable(getattr(service, required_method, None)):
        raise CliError("COMMAND_NOT_ENABLED", 409)
    return service


def scope_catalog() -> list[dict[str, object]]:
    """Build deterministic scope metadata derived from the registered command specs."""

    by_scope: dict[str, dict[str, object]] = {}
    risk_rank = {"read": 0, "write": 1}
    confirm_rank = {"none": 0, "session": 1}
    for spec in all_command_specs().values():
        group = spec.resolved_group
        domain_meta = DOMAIN_BY_KEY[spec.domain]
        group_meta = GROUP_BY_KEY[group]
        entry = by_scope.get(spec.scope)
        label = resolve_scope_label(
            spec.scope,
            "" if spec.scope in SCOPE_LABELS else spec.title_zh,
        )
        if entry is None:
            by_scope[spec.scope] = {
                "scope": spec.scope,
                "domain": spec.domain,
                "domain_label": domain_meta["label"],
                "group": group,
                "group_label": group_meta["label"],
                "label": label,
                "risk": spec.risk,
                "confirmation_mode": spec.confirmation_mode,
                "availability": spec.availability,
                "commands": [spec.command_id],
            }
        else:
            if risk_rank.get(spec.risk, 0) > risk_rank.get(str(entry["risk"]), 0):
                entry["risk"] = spec.risk
            if confirm_rank.get(spec.confirmation_mode, 0) > confirm_rank.get(
                str(entry["confirmation_mode"]), 0
            ):
                entry["confirmation_mode"] = spec.confirmation_mode
            if spec.availability == "available":
                entry["availability"] = "available"
            entry["commands"].append(spec.command_id)

    for entry in by_scope.values():
        entry["commands"] = sorted(entry["commands"])

    return sorted(
        by_scope.values(),
        key=lambda item: (
            GROUP_BY_KEY[str(item["group"])]["order"],
            0 if item["risk"] == "read" else (1 if item["confirmation_mode"] == "none" else 2),
            str(item["scope"]),
        ),
    )


def registered_scopes() -> frozenset[str]:
    return frozenset(spec.scope for spec in all_command_specs().values())


def describe_scopes(scopes: list[str]) -> list[dict[str, object]]:
    catalog = {str(item["scope"]): item for item in scope_catalog()}
    described = []
    for scope in scopes:
        entry = catalog.get(scope)
        if entry is None:
            continue
        described.append(
            {
                "scope": entry["scope"],
                "domain": entry["domain"],
                "domain_label": entry["domain_label"],
                "group": entry["group"],
                "group_label": entry["group_label"],
                "label": entry["label"],
                "risk": entry["risk"],
                "confirmation_mode": entry["confirmation_mode"],
            }
        )
    return described


def scope_presets() -> list[dict[str, object]]:
    """Generate deterministic read-only scope presets per active group plus all:read."""

    catalog = scope_catalog()
    read_entries = [
        item
        for item in catalog
        if item["risk"] == "read" and str(item["scope"]) not in RESTRICTED_READ_SCOPES
    ]
    presets: list[dict[str, object]] = []
    if read_entries:
        presets.append(
            {
                "name": "all:read",
                "label": "全部只读权限",
                "group": "all",
                "risk": "read",
                "scopes": [str(item["scope"]) for item in read_entries],
            }
        )
    for group_meta in GROUP_CATALOG:
        group = group_meta["group"]
        group_reads = [str(item["scope"]) for item in read_entries if item["group"] == group]
        if group_reads:
            presets.append(
                {
                    "name": f"{group}:read-all",
                    "label": f"{group_meta['label']}只读权限",
                    "group": group,
                    "risk": "read",
                    "scopes": group_reads,
                }
            )
    return presets


def domains_summary() -> list[dict[str, object]]:
    specs = list(all_command_specs().values())
    counts: dict[str, dict[str, int]] = {}
    for spec in specs:
        bucket = counts.setdefault(spec.domain, {"total": 0, "available": 0, "not_enabled": 0})
        bucket["total"] += 1
        if spec.availability == "available":
            bucket["available"] += 1
        else:
            bucket["not_enabled"] += 1
    return [
        {
            "domain": item["domain"],
            "label": item["label"],
            "order": item["order"],
            "command_count": counts.get(item["domain"], {}).get("total", 0),
            "available_count": counts.get(item["domain"], {}).get("available", 0),
            "not_enabled_count": counts.get(item["domain"], {}).get("not_enabled", 0),
        }
        for item in DOMAIN_CATALOG
    ]


def validate_registry_integrity() -> None:
    specs = all_command_specs()
    seen_paths: dict[tuple[str, ...], str] = {}
    scope_risks: dict[str, str] = {}
    session_domains: set[str] = set()
    for command_id, spec in specs.items():
        if spec.domain not in DOMAIN_BY_KEY:
            raise ValueError(f"Unknown domain {spec.domain!r} for {command_id}")
        if spec.resolved_group not in GROUP_BY_KEY:
            raise ValueError(f"Unknown group {spec.resolved_group!r} for {command_id}")
        if spec.risk not in {"read", "write"}:
            raise ValueError(f"Unsupported risk {spec.risk!r} for {command_id}")
        if spec.replacement_commands:
            if spec.availability != "not_enabled":
                raise ValueError(f"Only disabled commands may declare replacements: {command_id}")
            targets = spec.replacement_commands
            if len(set(targets)) != len(targets) or any(
                target not in specs or specs[target].availability != "available"
                for target in targets
            ):
                raise ValueError(f"Duplicate, missing or disabled replacement for {command_id}")
        if spec.transport not in VALID_TRANSPORTS:
            raise ValueError(f"Unsupported transport {spec.transport!r} for {command_id}")
        if spec.async_mode not in VALID_ASYNC_MODES:
            raise ValueError(f"Unsupported async_mode {spec.async_mode!r} for {command_id}")
        if not spec.scope or not spec.resolved_title:
            raise ValueError(f"Missing scope or title for {command_id}")
        previous_risk = scope_risks.get(spec.scope)
        if previous_risk is not None and previous_risk != spec.risk:
            raise ValueError(f"Mixed read/write risk on scope {spec.scope!r} ({command_id})")
        scope_risks[spec.scope] = spec.risk
        if spec.confirmation_mode == "session" and spec.availability == "available":
            session_domains.add(spec.domain)
        if spec.cli_path in seen_paths:
            raise ValueError(
                f"Duplicate cli_path {spec.cli_path!r}: {seen_paths[spec.cli_path]} vs {command_id}"
            )
        seen_paths[spec.cli_path] = command_id
    for domain in sorted(session_domains):
        service = get_domain_service(domain)
        if not callable(getattr(service, "cli_sensitive_authorize_plan", None)):
            raise ValueError(
                f"Domain {domain!r} registers session-confirmed commands but does not export "
                f"cli_sensitive_authorize_plan"
            )


def _normalize_http_ref(ref: str) -> str:
    return re.sub(r"\{[^}]+\}", "{_}", ref)


# CLI uploads and downloads use the controlled-file transport. The attachment
# list is part of the authorized requirement projection, not a second query.
EQUIVALENT_FILE_ENDPOINTS = {
    "POST /api/v1/annotation-projects/requirement-attachments": "file.upload",
    "GET /api/v1/annotation-projects/requirements/{_}/attachments": "requirement.get",
    "GET /api/v1/annotation-projects/requirements/{_}/attachments/{_}": "file.download",
    "GET /api/v1/annotation-projects/applications/{_}/attachments": "application.get",
    "GET /api/v1/annotation-projects/applications/{_}/attachments/{_}": "file.download",
}


def find_uncovered_business_endpoints(schema: dict[str, object]) -> list[str]:
    specs = all_command_specs()
    covered = {
        _normalize_http_ref(spec.http_reference) for spec in specs.values() if spec.http_reference
    }
    covered.update(
        route
        for route, command in EQUIVALENT_FILE_ENDPOINTS.items()
        if command in specs and specs[command].availability == "available"
    )
    paths = schema.get("paths") or {}
    if not isinstance(paths, dict):
        return []
    uncovered: list[str] = []
    for path, methods in sorted(paths.items()):
        if path.startswith(("/api/v1/assistant/", "/api/v1/iam/cli/")):
            continue
        if not isinstance(methods, dict):
            continue
        for method in methods:
            if str(method).lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            ref = _normalize_http_ref(f"{str(method).upper()} {path}")
            if ref in GLOBAL_EXCLUDED_ENDPOINTS:
                continue
            if ref not in covered:
                uncovered.append(f"{str(method).upper()} {path}")
    return uncovered
