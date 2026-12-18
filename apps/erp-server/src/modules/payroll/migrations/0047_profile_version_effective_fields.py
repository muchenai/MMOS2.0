"""区分发薪主体生效与调薪，按版本保留试用时长。"""

from django.db import migrations, models


def copy_latest_probation_months(apps, schema_editor):
    # 旧主档只记录了最新版本的试用时长，未保存的历史时长保持为空。
    version = apps.get_model("payroll", "PayrollProfileVersion")
    profile = apps.get_model("payroll", "PayrollPersonProfile")
    database = schema_editor.connection.alias
    latest = (
        version.objects.using(database)
        .filter(profile_id=models.OuterRef("profile_id"), status="EFFECTIVE")
        .order_by("-effective_from", "-sort_order", "-pk")
    )
    months = profile.objects.using(database).filter(pk=models.OuterRef("profile_id"))
    version.objects.using(database).filter(
        profile__probation_months__isnull=False, pk=models.Subquery(latest.values("pk")[:1])
    ).update(probation_months=models.Subquery(months.values("probation_months")[:1]))


class Migration(migrations.Migration):
    dependencies = [("payroll", "0046_cross_entity_statutory_deductions")]

    operations = [
        migrations.AddField(
            model_name="payrollprofileversion",
            name="entity_effective_from",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="payrollprofileversion",
            name="probation_months",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.RunPython(copy_latest_probation_months, migrations.RunPython.noop),
    ]
