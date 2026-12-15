from datetime import date

from django.db import migrations

DEFAULT_ENTITIES = (
    ("MUCHEN", "沐晨", "", "默认发薪主体"),
    ("CHENGCHEN", "橙晨", "", "默认发薪主体"),
)

NON_GRADE_LABEL_DESCRIPTIONS = {
    "线上实习生": "线上远程标注/交付实习生标准日成本",
    "线下实习生": "线下坐班标注/交付实习生标准日成本",
    "小语种实习生线上": "小语种线上实习生标准日成本",
    "小语种实习生线下": "小语种线下实习生标准日成本",
    "QA": "质量保障（QA）岗位标准日成本",
    "PA": "项目助理（PA）岗位标准日成本",
    "PM": "项目经理（PM）岗位标准日成本",
}


def seed_entities_and_descriptions(apps, schema_editor):
    db = schema_editor.connection.alias
    PayrollEntity = apps.get_model("payroll", "PayrollEntity")
    for code, name, taxpayer_id, region_note in DEFAULT_ENTITIES:
        PayrollEntity.objects.using(db).get_or_create(
            code=code,
            defaults={
                "name": name,
                "taxpayer_id": taxpayer_id,
                "region_note": region_note,
                "is_enabled": True,
                "version": 1,
            },
        )
    MonthlyCostLabelRate = apps.get_model("payroll", "MonthlyCostLabelRate")
    rates = MonthlyCostLabelRate.objects.using(db).filter(month=date(2026, 12, 1))
    for label, description in NON_GRADE_LABEL_DESCRIPTIONS.items():
        rates.filter(label=label, description="").update(description=description)


class Migration(migrations.Migration):
    dependencies = [
        ("payroll", "0017_loop1_foundation"),
    ]

    operations = [
        migrations.RunPython(seed_entities_and_descriptions, migrations.RunPython.noop),
    ]
