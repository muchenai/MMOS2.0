"""Idempotent 2026-12 rev 110 baseline seed for Cost Grade Configuration Center."""

from datetime import date

from django.db import migrations

from modules.payroll.use_cases.cost_grade_baseline import (
    BASELINE_PERSONAS_2026_12,
    BASELINE_STANDARDS_2026_12,
    DEFAULT_DELIVERY_DEPARTMENT_NAMES,
    DEFAULT_POSITION_MAPPING_SPECS,
)

DECEMBER = date(2026, 12, 1)


def seed_cost_grade_center_baseline(apps, schema_editor):
    db = schema_editor.connection.alias
    CostGradeStandard = apps.get_model("payroll", "CostGradeStandard")
    MonthlyCostLabelRate = apps.get_model("payroll", "MonthlyCostLabelRate")
    CostGradeDeliveryScopeVersion = apps.get_model("payroll", "CostGradeDeliveryScopeVersion")
    CostGradeDeliveryScopeItem = apps.get_model("payroll", "CostGradeDeliveryScopeItem")
    CostGradePositionMapping = apps.get_model("payroll", "CostGradePositionMapping")
    Organization = apps.get_model("organization", "Organization")
    Position = apps.get_model("organization", "Position")

    # 1. Seed 16 CostGradeStandard rows for 2026-12 (idempotent, never overwrites edited rows)
    for (
        label,
        display_name,
        salary_lower,
        salary_upper,
        median_value,
        median_unit,
        daily_rate,
        positioning,
    ) in BASELINE_STANDARDS_2026_12:
        CostGradeStandard.objects.using(db).get_or_create(
            month=DECEMBER,
            label=label,
            defaults={
                "display_name": display_name,
                "salary_lower": salary_lower,
                "salary_upper": salary_upper,
                "median_value": median_value,
                "median_unit": median_unit,
                "positioning": positioning,
                "persona": BASELINE_PERSONAS_2026_12.get(label, ""),
                "version": 1,
            },
        )
        # Ensure 2026-12 MonthlyCostLabelRate exists without ever overwriting existing rates
        MonthlyCostLabelRate.objects.using(db).get_or_create(
            month=DECEMBER,
            label=label,
            defaults={
                "daily_rate": daily_rate,
                "reference_salary_lower": salary_lower,
                "reference_salary_upper": salary_upper,
                "description": positioning[:255],
                "manually_maintained": False,
                "version": 1,
            },
        )

    # 2. Seed 2026-12 delivery department scope matching 「AI数据交付中心」 if present in DB
    delivery_roots = list(
        Organization.objects.using(db)
        .filter(
            organization_type="DEPARTMENT",
            deleted_at__isnull=True,
            organization_name__in=DEFAULT_DELIVERY_DEPARTMENT_NAMES,
        )
        .order_by("organization_id")
    )
    if not delivery_roots:
        return

    scope_version, _ = CostGradeDeliveryScopeVersion.objects.using(db).get_or_create(
        month=DECEMBER,
        defaults={"version": 1},
    )
    root_ids: set[int] = set()
    for dept in delivery_roots:
        CostGradeDeliveryScopeItem.objects.using(db).get_or_create(
            scope_version=scope_version,
            organization=dept,
            defaults={"include_descendants": True},
        )
        root_ids.add(dept.organization_id)

    children_by_parent: dict[int | None, list[int]] = {}
    for org_id, parent_id in (
        Organization.objects.using(db)
        .filter(deleted_at__isnull=True)
        .values_list("organization_id", "parent_id")
    ):
        children_by_parent.setdefault(parent_id, []).append(org_id)
    expanded_dept_ids = set(root_ids)
    stack = list(root_ids)
    while stack:
        current = stack.pop()
        for child_id in children_by_parent.get(current, ()):
            if child_id not in expanded_dept_ids:
                expanded_dept_ids.add(child_id)
                stack.append(child_id)

    # 3. Seed exact 2026-12 default position mappings for positions inside delivery subtree
    delivery_positions = list(
        Position.objects.using(db).filter(deleted_at__isnull=True).order_by("position_id")
    )
    for names, path_type, target_label, location_mode in DEFAULT_POSITION_MAPPING_SPECS:
        name_set = set(names)
        for pos in delivery_positions:
            pos_dept_id = pos.department_id or pos.organization_id
            if pos_dept_id not in expanded_dept_ids:
                continue
            if (pos.position_name or "").strip() not in name_set:
                continue
            if (
                CostGradePositionMapping.objects.using(db)
                .filter(month=DECEMBER, position=pos, is_active=True)
                .exists()
            ):
                continue
            CostGradePositionMapping.objects.using(db).create(
                month=DECEMBER,
                position=pos,
                path_type=path_type,
                target_label=target_label,
                location_mode=location_mode,
                is_active=True,
                version=1,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("payroll", "0055_cost_grade_center"),
        ("organization", "0018_payroll_217_phase2_completion"),
    ]

    operations = [
        migrations.RunPython(seed_cost_grade_center_baseline, migrations.RunPython.noop),
    ]
