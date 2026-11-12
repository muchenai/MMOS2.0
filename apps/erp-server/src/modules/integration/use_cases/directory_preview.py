"""完整快照→稳定 ID 差异证据，纯读取，不绑定身份、不写 HR/组织或登录授权。"""

from collections import Counter, defaultdict

from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import FeishuIdentity, UserPersonLink
from modules.organization.models import FeishuDepartmentMapping, FeishuPositionMapping

from ..models import FeishuPersonMapping, IntegrationSyncItem
from .directory_fingerprint import digest


def _item(batch, kind, key, before, after, target=None, classification="NEW", error=""):
    if target and target.company_id != batch.config.company_id:
        # 未回填或错误归属不能成为合法外键，更不能泄露外公司主档快照。
        target, before, classification, error = None, {}, "CONFLICT", "target_invalid"
    field = {"PERSON": "person", "DEPARTMENT": "organization", "POSITION": "position"}[kind]
    return IntegrationSyncItem(
        batch=batch,
        entity_kind=kind,
        item_key=f"{kind}:{digest(key)}",
        external_id=key if kind != "POSITION" else "",
        **{field: target},
        expected_version=(
            getattr(target, "assignment_version", getattr(target, "version", None))
            if target
            else None
        ),
        before_snapshot=before,
        after_snapshot=after,
        payload_digest=digest(after),
        classification=classification,
        error_code=error,
        status="CONFLICT" if error else "READY",
        action="KEEP"
        if classification in {"UNCHANGED", "NOT_VISIBLE", "CONFLICT"}
        else "IMPORT"
        if kind == "PERSON"
        else "CREATE"
        if target is None
        else "UPDATE",
    )


def classify_snapshot(batch, config, snapshot):
    scoped = dict(app_id=config.app_id, tenant_key=config.tenant.tenant_key)
    departments = {
        m.external_id: m
        for m in FeishuDepartmentMapping.objects.filter(**scoped).select_related("organization")
    }
    positions = defaultdict(list)
    for mapping in FeishuPositionMapping.objects.filter(**scoped).select_related("position"):
        positions[mapping.external_value].append(mapping)
    people = {
        m.open_id: m
        for m in FeishuPersonMapping.objects.filter(
            app_id=config.app_id, tenant=config.tenant
        ).select_related("person")
    }
    numbers = Counter(u["employee_no"] for u in snapshot["users"] if u["employee_no"])
    local_numbers = set(
        Person.objects.filter(employee_no__in=numbers).values_list("employee_no", flat=True)
    )
    identities = list(FeishuIdentity.objects.filter(**scoped))
    identity_indexes = {
        field: defaultdict(dict)
        for field in ("employee_no", "open_id", "feishu_user_id", "union_id")
    }
    for identity in identities:
        for field, index in identity_indexes.items():
            index[getattr(identity, field)][identity.pk] = identity
    links = dict(
        UserPersonLink.objects.filter(user_id__in=[i.user_id for i in identities]).values_list(
            "user_id", "person_id"
        )
    )
    assignments = defaultdict(list)
    for assignment in EmploymentAssignment.objects.filter(
        person_id__in={mapping.person_id for mapping in people.values()},
        status="ACTIVE",
        is_primary=True,
        effective_to__isnull=True,
        effective_from__lte=timezone.localdate(),
    ):
        assignments[assignment.person_id].append(assignment)
    items = []
    for row in snapshot["departments"]:
        mapping = departments.get(row["external_id"])
        target = mapping.organization if mapping else None
        before = (
            {} if not target else dict(name=target.organization_name, parent_id=target.parent_id)
        )
        parent = departments.get(row["parent_external_id"])
        parent_id = (
            config.company_id
            if row["parent_external_id"] == "0"
            else parent.organization_id
            if parent
            else None
        )
        after = {**row, "company_id": config.company_id, "parent_id": parent_id}
        error = (
            "target_invalid"
            if target and (target.company_id != config.company_id or target.status != "ACTIVE")
            else "parent_mapping_required"
            if parent_id is None
            else ""
        )
        classification = (
            "CONFLICT"
            if error
            else "NEW"
            if not target
            else "UNCHANGED"
            if before == dict(name=row["name"], parent_id=parent_id)
            else "CHANGED"
        )
        items.append(
            _item(
                batch,
                "DEPARTMENT",
                row["external_id"],
                before,
                after,
                target,
                classification,
                error,
            )
        )
    for title in sorted({u["job_title"] for u in snapshot["users"] if u["job_title"]}):
        matches = positions[title]
        target = matches[0].position if len(matches) == 1 else None
        error = (
            "position_mapping_ambiguous"
            if len(matches) > 1
            else "target_invalid"
            if target and (target.company_id != config.company_id or target.status != "ACTIVE")
            else ""
        )
        before = {"name": target.position_name} if target else {}
        classification = (
            "CONFLICT"
            if error
            else "NEW"
            if not target
            else "UNCHANGED"
            if target.position_name == title
            else "CHANGED"
        )
        items.append(
            _item(
                batch,
                "POSITION",
                title,
                before,
                dict(name=title, company_id=config.company_id),
                target,
                classification,
                error,
            )
        )
    for row in snapshot["users"]:
        mapping = people.get(row["open_id"])
        target = mapping.person if mapping else None
        department = (
            departments.get(row["department_ids"][0]) if len(row["department_ids"]) == 1 else None
        )
        title_matches = positions[row["job_title"]]
        position = title_matches[0].position if len(title_matches) == 1 else None
        error = ""
        if not row["employee_no"]:
            error = "employee_no_missing"
        elif numbers[row["employee_no"]] > 1:
            error = "employee_no_duplicate"
        elif mapping and (
            mapping.employee_no_snapshot != row["employee_no"]
            or target.employee_no != row["employee_no"]
            or any(
                getattr(mapping, f) and row.get(f) != getattr(mapping, f)
                for f in ("user_id", "union_id")
            )
        ):
            error = "identity_conflict"
        elif not mapping and row["employee_no"] in local_numbers:
            error = "person_mapping_required"
        elif target and (
            target.company_id != config.company_id
            or target.person_type != "INTERNAL"
            or target.status != "ACTIVE"
            or target.employment_status in {"LEFT", "LEAVING"}
        ):
            error = "target_invalid"
        elif len(row["department_ids"]) != 1:
            error = "primary_department_ambiguous"
        elif (
            not department
            or department.organization.company_id != config.company_id
            or department.organization.status != "ACTIVE"
        ):
            error = "department_mapping_required"
        elif len(title_matches) > 1:
            error = "position_mapping_ambiguous"
        elif (
            not position or position.company_id != config.company_id or position.status != "ACTIVE"
        ):
            error = "position_mapping_required"
        elif row["status"] != "ACTIVE":
            error = "external_inactive"
        elif target and (
            len(assignments[target.pk]) != 1
            or (
                assignments[target.pk][0].company_id,
                assignments[target.pk][0].organization_id,
                assignments[target.pk][0].position_id,
            )
            != (target.company_id, target.organization_id, target.position_id)
        ):
            error = "target_invalid"
        candidates = {}
        for field, value in (
            ("employee_no", row["employee_no"]),
            ("open_id", row["open_id"]),
            ("feishu_user_id", row.get("user_id")),
            ("union_id", row.get("union_id")),
        ):
            if field in {"employee_no", "open_id"} or value:
                candidates.update(identity_indexes[field].get(value, {}))
        for identity in candidates.values():
            same_number = identity.employee_no == row["employee_no"]
            same_ids = (
                identity.open_id == row["open_id"]
                or bool(row.get("user_id") and identity.feishu_user_id == row["user_id"])
                or bool(row.get("union_id") and identity.union_id == row["union_id"])
            )
            if (same_number or same_ids) and (
                not target
                or links.get(identity.user_id) != target.pk
                or identity.open_id != row["open_id"]
                or not same_number
                or any(
                    getattr(identity, attr) and row.get(field) != getattr(identity, attr)
                    for field, attr in [("user_id", "feishu_user_id"), ("union_id", "union_id")]
                )
            ):
                error = error or "identity_conflict"
                break
        before = (
            dict(
                name=target.name,
                department_id=target.organization_id,
                position_id=target.position_id,
            )
            if target
            else {}
        )
        after = {
            **row,
            "company_id": config.company_id,
            "department_id": department.organization_id if department else None,
            "position_id": position.pk if position else None,
        }
        classification = (
            "CONFLICT"
            if error
            else "NEW"
            if not target
            else "UNCHANGED"
            if before
            == dict(
                name=row["name"],
                department_id=after["department_id"],
                position_id=after["position_id"],
            )
            else "CHANGED"
        )
        items.append(
            _item(batch, "PERSON", row["open_id"], before, after, target, classification, error)
        )
    visible = {
        "PERSON": {u["open_id"] for u in snapshot["users"]},
        "DEPARTMENT": {d["external_id"] for d in snapshot["departments"]},
        "POSITION": {u["job_title"] for u in snapshot["users"]},
    }
    for kind, mapping_rows in [
        ("PERSON", people.items()),
        ("DEPARTMENT", departments.items()),
        ("POSITION", [(k, m) for k, rows in positions.items() for m in rows]),
    ]:
        for key, mapping in mapping_rows:
            target = getattr(
                mapping,
                {"PERSON": "person", "DEPARTMENT": "organization", "POSITION": "position"}[kind],
            )
            if key not in visible[kind] and target.company_id == config.company_id:
                # 多个职位对应同一文本时以明确本地 ID 区分不可见证据，不猜职位身份。
                missing_key = f"{key}:{target.pk}" if kind == "POSITION" else key
                items.append(_item(batch, kind, missing_key, {}, {}, target, "NOT_VISIBLE"))
    return items
