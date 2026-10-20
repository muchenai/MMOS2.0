"""Explicit configuration and submission-time audience capture."""

import hashlib
import json

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.hr import services as hr
from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    project_authorization_summary,
)
from modules.organization import services as organization

from ..dto.project_groups import GroupConfigurationInput
from ..feishu.apps import business_app
from ..models import (
    FeishuPersonMapping,
    FeishuSyncConfig,
    ProjectGroupConfiguration,
    ProjectGroupConfigurationCommand,
)

PERMISSION = "integration.configure_project_groups"


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def require_configuration(actor):
    summary = project_authorization_summary(
        actor, granular=business_permissions_enabled(), permission_codes=(PERMISSION,)
    )
    if summary["scopes"].get(PERMISSION) != "all":
        raise PermissionDenied


def trusted_sync(sync):
    app = business_app("project")
    if (
        not app.app_id
        or not app.app_secret
        or sync.app_id != app.app_id
        or sync.tenant.status != "ACTIVE"
        or not sync.tenant.tenant_key
        or sync.tenant.tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
        or not organization.group_company_valid(sync.company_id)
    ):
        raise ValueError("configuration_invalid")


def valid_person(person, company_id):
    return bool(
        person
        and person["company_id"] == company_id
        and person["status"] == "ACTIVE"
        and person["person_type"] == "INTERNAL"
        and person["employment_status"] != "LEFT"
        and person["employee_no"]
    )


def configuration_result(sync, config=None):
    return {
        "sync_config_id": sync.pk,
        "company_id": sync.company_id,
        "company_name": sync.company.organization_name,
        "app_id": sync.app_id,
        "tenant_name": sync.tenant.name,
        "enabled": config.enabled if config else False,
        "version": config.version if config else 0,
        "ceo_person_id": config.ceo_person_id if config else None,
        "ceo_label": config.ceo_person.name if config and config.ceo_person_id else "",
        "pmo_department_id": config.pmo_department_id if config else None,
        "pmo_department_label": config.pmo_department.organization_name
        if config and config.pmo_department_id
        else "",
        "execution_enabled": settings.FEISHU_PROJECT_GROUPS_ENABLED,
    }


def project_group_configurations(actor):
    require_configuration(actor)
    rows = []
    for sync in FeishuSyncConfig.objects.select_related("company", "tenant").order_by("id"):
        try:
            trusted_sync(sync)
        except ValueError:
            continue
        config = (
            ProjectGroupConfiguration.objects.filter(sync_config=sync)
            .select_related("ceo_person", "pmo_department")
            .first()
        )
        rows.append(configuration_result(sync, config))
    return rows


def project_group_configuration_options(actor, sync_config_id, *, search=""):
    require_configuration(actor)
    sync = get_object_or_404(
        FeishuSyncConfig.objects.select_related("tenant", "company"), pk=sync_config_id
    )
    try:
        trusted_sync(sync)
    except ValueError:
        raise HttpError(422, "同步配置未核实或已失效") from None
    return {
        "people": hr.group_person_options(sync.company_id, search),
        "departments": organization.group_department_options(sync.company_id, search),
    }


@transaction.atomic
def update_project_group_configuration(actor, sync_config_id, data):
    organization.lock_structure_mutation()
    require_configuration(actor)
    payload = validated(GroupConfigurationInput, data)
    sync = get_object_or_404(FeishuSyncConfig.objects.select_for_update(), pk=sync_config_id)
    try:
        trusted_sync(sync)
    except ValueError:
        raise HttpError(422, "同步配置未核实或已失效") from None
    digest = fingerprint({"sync_config_id": sync_config_id, **payload})
    prior = ProjectGroupConfigurationCommand.objects.filter(
        actor=actor, key=payload["idempotency_key"]
    ).first()
    if prior:
        if prior.fingerprint != digest:
            raise HttpError(409, "幂等键已用于不同配置")
        return prior.result
    config, _ = ProjectGroupConfiguration.objects.get_or_create(sync_config=sync)
    if config.version != payload["version"]:
        raise HttpError(409, "配置已更新，请刷新后重试")
    ceo, department = payload["ceo_person_id"], payload["pmo_department_id"]
    if ceo is not None and not valid_person(hr.group_people([ceo]).get(ceo), sync.company_id):
        raise HttpError(422, "CEO须为本公司有效内部人员")
    if department is not None and not organization.group_department_valid(
        sync.company_id, department
    ):
        raise HttpError(422, "PMO须为本公司有效部门")
    if payload["enabled"] and (not ceo or not department):
        raise HttpError(422, "启用前须选择CEO和PMO部门")
    if (
        payload["enabled"]
        and ProjectGroupConfiguration.objects.filter(
            enabled=True, sync_config__company_id=sync.company_id, sync_config__app_id=sync.app_id
        )
        .exclude(pk=config.pk)
        .exists()
    ):
        raise HttpError(409, "本公司应用已有启用配置")
    before = {
        "enabled": config.enabled,
        "version": config.version,
        "ceo_person_id": config.ceo_person_id,
        "pmo_department_id": config.pmo_department_id,
    }
    config.enabled, config.ceo_person_id, config.pmo_department_id = (
        payload["enabled"],
        ceo,
        department,
    )
    config.version += 1
    config.save()
    result = configuration_result(sync, config)
    ProjectGroupConfigurationCommand.objects.create(
        actor=actor,
        key=payload["idempotency_key"],
        configuration=config,
        fingerprint=digest,
        result=result,
    )
    record_business_operation(
        actor=actor,
        action="project_group.configuration_updated",
        object_type="project_group_configuration",
        object_id=config.pk,
        before=before,
        after={k: result[k] for k in ("enabled", "version", "ceo_person_id", "pmo_department_id")},
    )
    return result


def capture_project_group_audience(
    *, actor, pm_id, roles, customer_name, project_name, main_project_name=""
):
    """Return complete frozen evidence OR a safe failure; never block ERP submission."""
    snapshot = {
        "schema": 1,
        "customer_name": customer_name,
        "project_name": project_name,
        **({"main_project_name": main_project_name} if main_project_name else {}),
        "members": [],
        "error": "",
    }
    try:
        initiator = active_person_id(actor)
        if not pm_id or not initiator:
            raise ValueError("person_invalid")
        selected = {
            "pm": pm_id,
            "initiator": initiator,
            **{k: v for k, v in roles.items() if v is not None},
        }
        people = hr.group_people(selected.values())
        company_id = people.get(pm_id, {}).get("company_id")
        configs = list(
            ProjectGroupConfiguration.objects.filter(
                enabled=True,
                sync_config__company_id=company_id,
                sync_config__app_id=business_app("project").app_id,
            ).select_related("sync_config__tenant")
        )
        if len(configs) != 1:
            raise ValueError("configuration_missing" if not configs else "configuration_ambiguous")
        config = configs[0]
        sync = config.sync_config
        trusted_sync(sync)
        if (
            not organization.group_department_valid(company_id, config.pmo_department_id)
            or not config.ceo_person_id
        ):
            raise ValueError("configuration_invalid")
        selected["ceo"] = config.ceo_person_id
        staff = hr.group_department_staff(company_id, config.pmo_department_id)
        ids = sorted(set([*selected.values(), *staff]))
        snapshot.update(
            config_id=config.pk,
            config_version=config.version,
            sync_config_id=sync.pk,
            company_id=company_id,
            app_id=sync.app_id,
            tenant_id=sync.tenant_id,
            tenant_key=sync.tenant.tenant_key,
            roles=selected,
            pmo_department_id=config.pmo_department_id,
            pmo_person_ids=staff,
        )
        people = hr.group_people(ids)
        mappings = {
            row.person_id: row
            for row in FeishuPersonMapping.objects.filter(
                app_id=sync.app_id, tenant=sync.tenant, person_id__in=ids
            )
        }
        seen = set()
        for person_id in ids:
            person, mapping = people.get(person_id), mappings.get(person_id)
            if not valid_person(person, company_id):
                raise ValueError("person_invalid")
            if (
                not mapping
                or mapping.employee_no_snapshot != person["employee_no"]
                or mapping.open_id in seen
            ):
                raise ValueError("identity_invalid")
            seen.add(mapping.open_id)
            snapshot["members"].append(
                {
                    "person_id": person_id,
                    "name": person["name"],
                    "employee_no": person["employee_no"],
                    "mapping_id": mapping.pk,
                    "mapping_version": mapping.version,
                    "open_id": mapping.open_id,
                }
            )
        if not all(
            isinstance(v, str) and v.strip()
            for v in (customer_name, main_project_name or project_name)
        ):
            raise ValueError("name_incomplete")
        if len(seen) > 50:
            raise ValueError("member_limit")
    except ValueError as error:
        snapshot["error"] = str(error)
    return snapshot


def validate_frozen_audience(snapshot):
    if snapshot.get("schema") != 1:
        raise ValueError("snapshot_missing")
    if snapshot.get("error"):
        raise ValueError(snapshot["error"])
    if not settings.FEISHU_PROJECT_GROUPS_ENABLED:
        raise ValueError("execution_disabled")
    config = (
        ProjectGroupConfiguration.objects.filter(pk=snapshot["config_id"], enabled=True)
        .select_related("sync_config__tenant")
        .first()
    )
    if not config:
        raise ValueError("configuration_disabled")
    sync = config.sync_config
    trusted_sync(sync)
    if (sync.pk, sync.company_id, sync.app_id, sync.tenant_id, sync.tenant.tenant_key) != (
        snapshot["sync_config_id"],
        snapshot["company_id"],
        snapshot["app_id"],
        snapshot["tenant_id"],
        snapshot["tenant_key"],
    ):
        raise ValueError("configuration_invalid")
    members = snapshot["members"]
    if not members or len(members) > 50 or len({m["open_id"] for m in members}) != len(members):
        raise ValueError("member_limit")
    people = hr.group_people(m["person_id"] for m in members)
    mappings = {
        m.pk: m
        for m in FeishuPersonMapping.objects.filter(pk__in=[m["mapping_id"] for m in members])
    }
    for frozen in members:
        person, mapping = people.get(frozen["person_id"]), mappings.get(frozen["mapping_id"])
        if not valid_person(person, snapshot["company_id"]):
            raise ValueError("person_invalid")
        if (
            not mapping
            or (
                mapping.person_id,
                mapping.version,
                mapping.open_id,
                mapping.employee_no_snapshot,
                mapping.app_id,
                mapping.tenant_id,
            )
            != (
                frozen["person_id"],
                frozen["mapping_version"],
                frozen["open_id"],
                person["employee_no"],
                snapshot["app_id"],
                snapshot["tenant_id"],
            )
            or person["employee_no"] != frozen["employee_no"]
        ):
            raise ValueError("identity_invalid")
