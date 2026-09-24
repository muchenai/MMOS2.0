"""飞书组织快照预览及一次性初始化。"""

import hashlib
import json
import uuid
from datetime import date

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction

from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity
from modules.organization.models import Organization, Position
from modules.organization.services import save_department, save_position

from ..feishu.organization_client import DirectorySnapshot, FeishuOrganizationClient
from ..models import OrganizationExternalMap, OrganizationSyncBatch


def _context(actor) -> tuple[str, str]:
    if not actor.is_active or not actor.has_perm("organization.manage_organization"):
        raise PermissionDenied
    tenants = settings.FEISHU_ALLOWED_TENANT_KEYS
    if len(tenants) != 1 or not settings.FEISHU_CLIENT_ID:
        raise ValueError("tenant_configuration_invalid")
    return settings.FEISHU_CLIENT_ID, tenants[0]


def _state_hash(employee_numbers: list[str]) -> str:
    state = [
        list(
            Organization.objects.order_by("pk").values_list(
                "pk", "organization_code", "organization_name", "parent_id", "status"
            )
        ),
        list(
            Position.objects.order_by("pk").values_list(
                "pk", "position_code", "position_name", "organization_id", "status"
            )
        ),
        list(
            Person.objects.filter(employee_no__in=employee_numbers)
            .order_by("pk")
            .values_list("pk", "employee_no", "organization_id", "position_id", "status")
        ),
    ]
    encoded = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _code(prefix: str, external_id: str) -> str:
    return f"FS-{prefix}-{hashlib.sha256(external_id.encode()).hexdigest()[:20].upper()}"


def _snapshot_data(snapshot: DirectorySnapshot) -> dict:
    return {
        "departments": list(snapshot.departments),
        "job_titles": list(snapshot.job_titles),
        "users": list(snapshot.users),
        "scope": snapshot.scope,
    }


def _conflict(kind: str, external_id: str, code: str, severity: str = "BLOCK") -> dict:
    return {"kind": kind, "external_id": external_id, "code": code, "severity": severity}


def _review_items(plan: dict, app_id: str, tenant_key: str) -> list[dict]:
    mappings = {
        (mapping.kind, mapping.company_id, mapping.external_id): mapping
        for mapping in OrganizationExternalMap.objects.filter(app_id=app_id, tenant_key=tenant_key)
    }
    items = []
    for row in plan["departments"]:
        external_id = row["open_department_id"]
        mapping = mappings.get(("DEPARTMENT", 0, external_id))
        current = Organization.objects.filter(pk=mapping.internal_id).first() if mapping else None
        items.append(
            {
                "kind": "DEPARTMENT",
                "external_id": external_id,
                "before": (
                    {"name": current.organization_name, "parent_id": current.parent_id}
                    if current
                    else {}
                ),
                "after": {
                    "name": row["name"],
                    "parent_department_id": row["parent_department_id"],
                    "company_id": plan["companies"][external_id],
                },
            }
        )
    for row in plan["titles"]:
        external_id = row["job_title_id"]
        company_id = row["company_id"]
        mapping = mappings.get(("POSITION", company_id, external_id))
        current = Position.objects.filter(pk=mapping.internal_id).first() if mapping else None
        items.append(
            {
                "kind": "POSITION",
                "external_id": external_id,
                "before": {"name": current.position_name} if current else {},
                "after": {"name": row["name"], "company_id": company_id},
            }
        )
    for row in plan["people"]:
        current = Person.objects.filter(employee_no=row["employee_no"]).first()
        items.append(
            {
                "kind": "PERSON",
                "external_id": row["open_id"],
                "before": (
                    {
                        "employee_no": current.employee_no,
                        "name": current.name,
                        "department_id": current.organization_id,
                        "position_id": current.position_id,
                    }
                    if current
                    else {}
                ),
                "after": {
                    "employee_no": row["employee_no"],
                    "name": current.name if current else row["name"],
                    "department_external_id": row["department_external_id"],
                    "title_external_id": row["title_external_id"],
                },
            }
        )
    return items


def _plan(snapshot: dict, company_roots: dict, app_id: str, tenant_key: str) -> dict:
    departments = {row["open_department_id"]: row for row in snapshot["departments"]}
    titles = snapshot["job_titles"]
    users = snapshot["users"]
    conflicts = []
    if not departments:
        conflicts.append(_conflict("DEPARTMENT", "", "empty_department_scope"))
    companies: dict[str, int] = {}
    ordering: list[dict] = []
    visiting = set()

    def resolve(external_id: str) -> int | None:
        if external_id in companies:
            return companies[external_id]
        if external_id in visiting:
            conflicts.append(_conflict("DEPARTMENT", external_id, "department_cycle"))
            return None
        row = departments.get(external_id)
        if row is None:
            conflicts.append(_conflict("DEPARTMENT", external_id, "department_not_visible"))
            return None
        visiting.add(external_id)
        parent_id = row["parent_department_id"]
        if parent_id == "0":
            company_id = company_roots.get(external_id)
            company = Organization.objects.filter(
                pk=company_id, organization_type="COMPANY"
            ).first()
            if company is None:
                conflicts.append(_conflict("DEPARTMENT", external_id, "company_mapping_missing"))
                company_id = None
        else:
            company_id = resolve(parent_id)
        visiting.remove(external_id)
        if company_id is not None:
            companies[external_id] = company_id
            ordering.append(row)
        return company_id

    for external_id in departments:
        resolve(external_id)

    existing_maps = {
        (item.kind, item.company_id, item.external_id): item
        for item in OrganizationExternalMap.objects.filter(app_id=app_id, tenant_key=tenant_key)
    }
    departments_new = 0
    for row in ordering:
        external_id = row["open_department_id"]
        mapping = existing_maps.get(("DEPARTMENT", 0, external_id))
        if mapping is None:
            code = _code("D", external_id)
            if Organization.objects.filter(organization_code=code).exists():
                conflicts.append(_conflict("DEPARTMENT", external_id, "department_code_collision"))
            else:
                departments_new += 1
        elif not Organization.objects.filter(pk=mapping.internal_id).exists():
            conflicts.append(_conflict("DEPARTMENT", external_id, "department_mapping_broken"))

    title_by_name: dict[str, list[dict]] = {}
    for row in titles:
        title_by_name.setdefault(row["name"], []).append(row)
    for name, matches in title_by_name.items():
        if len(matches) > 1:
            conflicts.append(_conflict("POSITION", name, "duplicate_job_title_name"))
    title_companies: set[tuple[int, str]] = set()
    people_rows = []
    seen_employee_no = set()
    for user in users:
        open_id = user["open_id"]
        employee_no = user["employee_no"]
        if user["status"] != "ACTIVE":
            conflicts.append(_conflict("PERSON", open_id, "inactive_user", "SKIP"))
            continue
        if not employee_no:
            conflicts.append(_conflict("PERSON", open_id, "missing_employee_no", "SKIP"))
            continue
        if employee_no in seen_employee_no:
            conflicts.append(_conflict("PERSON", open_id, "duplicate_employee_no"))
            continue
        seen_employee_no.add(employee_no)
        ids = user["department_ids"]
        if len(ids) != 1:
            conflicts.append(_conflict("PERSON", open_id, "primary_department_ambiguous", "SKIP"))
            continue
        department_id = ids[0]
        company_id = companies.get(department_id)
        if company_id is None:
            conflicts.append(_conflict("PERSON", open_id, "department_not_visible", "SKIP"))
            continue
        title_id = None
        if user["job_title"]:
            candidates = title_by_name.get(user["job_title"], [])
            if len(candidates) != 1:
                conflicts.append(_conflict("PERSON", open_id, "job_title_ambiguous", "SKIP"))
                continue
            title_id = candidates[0]["job_title_id"]
            title_companies.add((company_id, title_id))
        person = Person.objects.filter(employee_no=employee_no).first()
        identity = FeishuIdentity.objects.filter(
            app_id=app_id, tenant_key=tenant_key, employee_no=employee_no
        ).first()
        if identity is not None and identity.open_id != open_id:
            conflicts.append(_conflict("PERSON", open_id, "identity_conflict"))
            continue
        person_map = existing_maps.get(("PERSON", 0, open_id))
        if person_map is not None and (person is None or person_map.internal_id != person.pk):
            conflicts.append(_conflict("PERSON", open_id, "person_mapping_broken"))
            continue
        if person is not None and person.organization_id is not None:
            department_map = existing_maps.get(("DEPARTMENT", 0, department_id))
            if department_map is None or department_map.internal_id != person.organization_id:
                conflicts.append(_conflict("PERSON", open_id, "assignment_conflict", "SKIP"))
                continue
        if person is not None and person.position_id is not None:
            position_map = existing_maps.get(("POSITION", company_id, title_id))
            if position_map is None or position_map.internal_id != person.position_id:
                conflicts.append(_conflict("PERSON", open_id, "assignment_conflict", "SKIP"))
                continue
        people_rows.append(
            {
                "open_id": open_id,
                "employee_no": employee_no,
                "name": user["name"],
                "department_external_id": department_id,
                "title_external_id": title_id,
                "company_id": company_id,
            }
        )

    if len(set(companies.values())) == 1:
        company_id = next(iter(companies.values()))
        title_companies.update(
            (company_id, title["job_title_id"]) for title in titles if title["status"]
        )
    title_by_id = {row["job_title_id"]: row for row in titles}
    positions_new = 0
    for company_id, title_id in title_companies:
        mapping = existing_maps.get(("POSITION", company_id, title_id))
        if mapping is None:
            code = _code("P", f"{company_id}:{title_id}")
            if Position.objects.filter(position_code=code).exists():
                conflicts.append(_conflict("POSITION", title_id, "position_code_collision"))
            else:
                positions_new += 1
        elif not Position.objects.filter(
            pk=mapping.internal_id, organization_id=company_id
        ).exists():
            conflicts.append(_conflict("POSITION", title_id, "position_mapping_broken"))
        title = title_by_id[title_id]
        if (
            Position.objects.filter(
                organization_id=company_id, position_name=title["name"], status="ACTIVE"
            )
            .exclude(pk=mapping.internal_id if mapping else None)
            .exists()
        ):
            conflicts.append(_conflict("POSITION", title_id, "position_name_collision"))

    return {
        "departments": ordering,
        "companies": companies,
        "titles": [
            {"company_id": company_id, **title_by_id[title_id]}
            for company_id, title_id in sorted(title_companies)
        ],
        "people": people_rows,
        "counts": {
            "departments_new": departments_new,
            "positions_new": positions_new,
            "people_new": sum(
                not Person.objects.filter(employee_no=row["employee_no"]).exists()
                for row in people_rows
            ),
        },
        "conflicts": conflicts,
    }


def preview_organization_import(
    actor, company_roots: dict[str, int], *, snapshot: DirectorySnapshot | None = None
) -> dict:
    app_id, tenant_key = _context(actor)
    if not isinstance(company_roots, dict) or not company_roots:
        raise ValueError("company_mapping_missing")
    if snapshot is None:
        snapshot = FeishuOrganizationClient().fetch_snapshot()
    data = _snapshot_data(snapshot)
    plan = _plan(data, company_roots, app_id, tenant_key)
    review_items = _review_items(plan, app_id, tenant_key)
    version = uuid.uuid4().hex
    data["erp_state_hash"] = _state_hash(
        [user["employee_no"] for user in data["users"] if user["employee_no"]]
    )
    data["review_items"] = review_items
    blocked = any(item["severity"] == "BLOCK" for item in plan["conflicts"])
    batch = OrganizationSyncBatch.objects.create(
        app_id=app_id,
        tenant_key=tenant_key,
        direction="IMPORT",
        status="BLOCKED" if blocked else "PREVIEWED",
        actor_id=actor.pk,
        preview_version=version,
        snapshot_hash=snapshot.snapshot_hash,
        snapshot=data,
        company_roots=company_roots,
        counts=plan["counts"],
        conflicts=plan["conflicts"],
    )
    return {
        "batch_id": batch.pk,
        "version": version,
        "status": batch.status,
        "counts": plan["counts"],
        "conflicts": plan["conflicts"],
        "items": review_items,
    }


@transaction.atomic
def execute_organization_import(actor, batch_id: int, version: str) -> dict:
    from modules.hr.services import import_primary_assignments

    app_id, tenant_key = _context(actor)
    batch = OrganizationSyncBatch.objects.select_for_update().get(
        pk=batch_id, app_id=app_id, tenant_key=tenant_key, direction="IMPORT"
    )
    if batch.preview_version != version:
        raise ValueError("stale_preview")
    if batch.status == "APPLIED":
        return batch.counts
    if batch.status != "PREVIEWED":
        raise ValueError("import_not_ready")
    if FeishuOrganizationClient().fetch_snapshot().snapshot_hash != batch.snapshot_hash:
        raise ValueError("stale_snapshot")
    data = batch.snapshot
    employee_numbers = [user["employee_no"] for user in data["users"] if user["employee_no"]]
    if data["erp_state_hash"] != _state_hash(employee_numbers):
        raise ValueError("stale_preview")
    plan = _plan(data, batch.company_roots, app_id, tenant_key)
    if any(item["severity"] == "BLOCK" for item in plan["conflicts"]):
        raise ValueError("import_conflict")
    department_ids = {}
    for row in plan["departments"]:
        external_id = row["open_department_id"]
        company_id = plan["companies"][external_id]
        parent_external_id = row["parent_department_id"]
        parent_id = (
            batch.company_roots[external_id]
            if parent_external_id == "0"
            else department_ids[parent_external_id]
        )
        mapping = OrganizationExternalMap.objects.filter(
            app_id=app_id,
            tenant_key=tenant_key,
            kind="DEPARTMENT",
            company_id=0,
            external_id=external_id,
        ).first()
        department = save_department(
            actor,
            {
                "organization_code": (
                    Organization.objects.get(pk=mapping.internal_id).organization_code
                    if mapping
                    else _code("D", external_id)
                ),
                "organization_name": row["name"],
                "parent_id": parent_id,
                "status": "ACTIVE",
            },
            mapping.internal_id if mapping else None,
        )
        department_ids[external_id] = department.pk
        if mapping is None:
            OrganizationExternalMap.objects.create(
                app_id=app_id,
                tenant_key=tenant_key,
                kind="DEPARTMENT",
                company_id=0,
                external_id=external_id,
                internal_id=department.pk,
                external_name=row["name"],
                last_pushed={"name": row["name"], "parent_department_id": parent_external_id},
            )
    position_ids = {}
    for row in plan["titles"]:
        company_id = row["company_id"]
        external_id = row["job_title_id"]
        mapping = OrganizationExternalMap.objects.filter(
            app_id=app_id,
            tenant_key=tenant_key,
            kind="POSITION",
            company_id=company_id,
            external_id=external_id,
        ).first()
        position = save_position(
            actor,
            {
                "position_code": (
                    Position.objects.get(pk=mapping.internal_id).position_code
                    if mapping
                    else _code("P", f"{company_id}:{external_id}")
                ),
                "position_name": row["name"],
                "company_id": company_id,
                "status": "ACTIVE" if row["status"] else "INACTIVE",
            },
            mapping.internal_id if mapping else None,
        )
        position_ids[(company_id, external_id)] = position.pk
        if mapping is None:
            OrganizationExternalMap.objects.create(
                app_id=app_id,
                tenant_key=tenant_key,
                kind="POSITION",
                company_id=company_id,
                external_id=external_id,
                internal_id=position.pk,
                external_name=row["name"],
                last_pushed={"name": row["name"]},
            )
    assignment_rows = [
        {
            "employee_no": row["employee_no"],
            "name": row["name"],
            "organization_id": department_ids[row["department_external_id"]],
            "position_id": position_ids.get((row["company_id"], row["title_external_id"])),
        }
        for row in plan["people"]
    ]
    import_primary_assignments(assignment_rows, effective_on=date.today(), source_batch_id=batch.pk)
    for row in plan["people"]:
        person = Person.objects.get(employee_no=row["employee_no"])
        OrganizationExternalMap.objects.get_or_create(
            app_id=app_id,
            tenant_key=tenant_key,
            kind="PERSON",
            company_id=0,
            external_id=row["open_id"],
            defaults={
                "internal_id": person.pk,
                "external_name": row["name"],
                "last_pushed": {
                    "department_ids": [row["department_external_id"]],
                    "job_title": next(
                        (
                            item["name"]
                            for item in plan["titles"]
                            if item["job_title_id"] == row["title_external_id"]
                        ),
                        "",
                    ),
                },
            },
        )
    batch.status = "APPLIED"
    batch.save(update_fields=["status", "updated_at"])
    record_business_operation(
        actor=actor,
        action="organization.imported",
        object_type="organization_sync_batch",
        object_id=batch.pk,
        after={"status": "APPLIED", **batch.counts},
    )
    return batch.counts
