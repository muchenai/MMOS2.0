import os
from collections import defaultdict

from django.db import migrations

from ._attendance_retirement import BASE_TARGETS, RetirementSnapshot
from ._attendance_retirement_archive import ARCHIVE_ENV, KEY_ENV, RetirementError, checked_archive

TRANSFERRED_PERMISSIONS = [
    ("view_monthly_attendance", "查看月度出勤"),
    ("submit_monthly_attendance", "提交月度出勤"),
    ("review_monthly_attendance", "审核逾期月度出勤"),
]


def verify_and_transfer(apps, schema_editor):
    connection = schema_editor.connection
    snapshot = RetirementSnapshot(apps, connection)
    snapshot.lock(retiring=True)
    snapshot.require_settled()
    if snapshot.has_history():
        checked_archive(os.environ.get(ARCHIVE_ENV), os.environ.get(KEY_ENV), snapshot.sections)

    content_types = apps.get_model("contenttypes", "ContentType").objects.using(connection.alias)
    permissions = apps.get_model("auth", "Permission").objects.using(connection.alias)
    target, _ = content_types.get_or_create(app_label="annotation", model="attendancemonth")
    by_code = defaultdict(list)
    for permission in permissions.filter(
        content_type__app_label="annotation", codename__in=dict(TRANSFERRED_PERMISSIONS)
    ).select_related("content_type"):
        by_code[permission.codename].append(permission)
    for code, name in TRANSFERRED_PERMISSIONS:
        matches = by_code[code]
        if not matches:
            permissions.create(content_type_id=target.pk, codename=code, name=name)
        elif len(matches) == 1 and matches[0].content_type.model in {
            "monthlyattendancesubmission",
            "attendancemonth",
        }:
            permissions.filter(pk=matches[0].pk).update(content_type_id=target.pk, name=name)
        else:
            raise RetirementError(f"retirement_permission_conflict {code}")


class Migration(migrations.Migration):
    atomic = True
    dependencies = list(BASE_TARGETS)
    operations = [
        # Application rollback requires restoring the backup and reconciling later
        # writes. RunPython deliberately has no reverse that could recreate empty tables.
        migrations.RunPython(verify_and_transfer),
        migrations.AlterModelOptions(
            name="attendancemonth",
            options={
                "default_permissions": (),
                "permissions": [
                    ("manage_attendance_scope", "维护出勤责任范围"),
                    ("view_attendance_month_summary", "查看全量人员月度出勤汇总"),
                    ("reconcile_attendance_duplicates", "核对跨 PM 疑似重复出勤"),
                    *TRANSFERRED_PERMISSIONS,
                ],
            },
        ),
        migrations.RemoveField(model_name="monthlyattendancesubmission", name="edited_from"),
        migrations.DeleteModel(name="AttendanceLegacyMapping"),
        migrations.DeleteModel(name="EffectiveMonthlyAttendance"),
        migrations.DeleteModel(name="MonthlyAttendanceRow"),
        migrations.DeleteModel(name="MonthlyAttendanceSubmission"),
        migrations.DeleteModel(name="AttendanceBatchRow"),
        migrations.DeleteModel(name="AttendanceBatch"),
    ]
