from zoneinfo import ZoneInfo

from django.db import migrations, models


def backfill_relation_review_state(apps, schema_editor):
    Participation = apps.get_model("annotation", "ProjectOutputParticipation")
    Resignation = apps.get_model("hr", "Resignation")
    effective_dates = {}
    for person_id, effective_at in (
        Resignation.objects.filter(
            person_id__isnull=False,
            status="APPLIED",
            change__effective_at__isnull=False,
        )
        .order_by("person_id", "-change__effective_at")
        .values_list("person_id", "change__effective_at")
    ):
        effective_dates.setdefault(person_id, effective_at)

    updates = []
    beijing = ZoneInfo("Asia/Shanghai")
    for row in Participation.objects.filter(person_id__isnull=False).iterator(chunk_size=500):
        effective_at = effective_dates.get(row.person_id)
        if effective_at is None:
            continue
        state = (
            "HISTORICAL"
            if row.last_work_date < effective_at.astimezone(beijing).date()
            else "PENDING_REVIEW"
        )
        if row.relation_review_state == state:
            continue
        row.relation_review_state = state
        updates.append(row)
        if len(updates) >= 500:
            Participation.objects.bulk_update(updates, ["relation_review_state"])
            updates.clear()
    if updates:
        Participation.objects.bulk_update(updates, ["relation_review_state"])


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0157_merge_personnel_scheduling_and_member_permissions"),
        ("hr", "0056_onboarding_anomaly_dispatches"),
    ]

    operations = [
        migrations.AddField(
            model_name="projectoutputparticipation",
            name="relation_review_state",
            field=models.CharField(
                choices=[
                    ("NORMAL", "正常"),
                    ("HISTORICAL", "历史关系"),
                    ("PENDING_REVIEW", "待核对"),
                ],
                default="NORMAL",
                max_length=24,
            ),
        ),
        migrations.RunPython(backfill_relation_review_state, migrations.RunPython.noop),
    ]
