"""培训通过补写显式 outcome。

历史数据用“缺少 outcome 字段”表示当天培训通过；现在通过也写入 outcome="passed"，
避免“记录存在但未填结果”被误读为通过。本迁移只补缺失字段，不改其他值。
"""

from django.db import migrations

TRAINING_DAYS = ("day_1", "day_2")


def add_explicit_passed_outcome(apps, schema_editor):
    Candidate = apps.get_model("hr", "Candidate")
    for candidate in Candidate.objects.only("id", "details").iterator(chunk_size=500):
        details = candidate.details if isinstance(candidate.details, dict) else None
        if not details:
            continue
        training = details.get("local_training")
        if not isinstance(training, dict):
            continue
        changed = False
        for day in TRAINING_DAYS:
            entry = training.get(day)
            if not isinstance(entry, dict) or "outcome" in entry:
                continue
            # 通过记录带 passed_at / passed_date；淘汰与储备记录本来就有 outcome。
            if entry.get("passed_at") or entry.get("passed_date"):
                entry["outcome"] = "passed"
                changed = True
        if changed:
            candidate.details = {**details, "local_training": training}
            candidate.save(update_fields=["details"])


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0056_onboarding_anomaly_dispatches"),
    ]

    operations = [
        migrations.RunPython(add_explicit_passed_outcome, migrations.RunPython.noop),
    ]
