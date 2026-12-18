import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("integration", "0068_file_object_social_security_receipt"),
    ]

    operations = [
        migrations.CreateModel(
            name="AttendanceApprovalHistoryItem",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("generation", models.PositiveIntegerField()),
                (
                    "history",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="items",
                        to="integration.attendanceapprovalhistory",
                    ),
                ),
                (
                    "read",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        to="integration.attendanceapprovalread",
                    ),
                ),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("history", "read"), name="attendance_history_read_uq"
                    )
                ],
            },
        ),
        # Only an intact history key proves membership. Keep the original discovered
        # counts so a key already overwritten by an event cannot imply completion.
        migrations.RunSQL(
            """
            INSERT INTO integration_attendanceapprovalhistoryitem (history_id, read_id, generation)
            SELECT h.id, r.id, r.generation
            FROM integration_attendanceapprovalread r
            JOIN integration_attendanceapprovalhistory h
              ON h.id::text = split_part(r.request_key, ':', 2)
             AND h.config_id = r.config_id AND h.config_version = r.config_version
             AND h.approval_code = r.approval_code
            WHERE r.request_key LIKE 'history:%:%'
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
