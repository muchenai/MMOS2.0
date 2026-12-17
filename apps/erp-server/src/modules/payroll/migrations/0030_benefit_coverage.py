from django.conf import settings
from django.db import migrations, models


def pk():
    return (
        "id",
        models.BigAutoField(
            auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
        ),
    )


def fk(to, **kwargs):
    return models.ForeignKey(to, on_delete=models.PROTECT, **kwargs)


def char(n, **kwargs):
    return models.CharField(max_length=n, **kwargs)


class Migration(migrations.Migration):
    dependencies = [("payroll", "0026_merge_subsidies_and_drafts")]
    operations = [
        migrations.CreateModel(
            name="CoverageProfile",
            fields=[
                pk(),
                ("kind", char(12, choices=[("FUND", "公积金"), ("LIABILITY", "责任险")])),
                ("person", fk("hr.person")),
                ("entity", fk("payroll.payrollentity")),
                ("state", char(12, default="NONE")),
                ("start_month", models.DateField(null=True)),
                ("stop_month", models.DateField(null=True)),
                ("effective_on", models.DateField(null=True)),
                ("city", char(80, blank=True)),
                ("account_tail", char(4, blank=True)),
                ("private_detail", models.TextField(blank=True)),
                ("key_version", char(64, blank=True)),
                ("base", models.DecimalField(decimal_places=2, max_digits=14, null=True)),
                ("personal_rate", models.DecimalField(decimal_places=4, max_digits=7, null=True)),
                ("employer_rate", models.DecimalField(decimal_places=4, max_digits=7, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "default_permissions": (),
                "permissions": [
                    ("view_housing_fund", "查看公积金档案及实缴对账"),
                    ("manage_housing_fund", "办理公积金增减员及回执"),
                    ("view_intern_liability", "查看线下实习生责任险台账"),
                    ("manage_intern_liability", "办理责任险增减员与账单"),
                    ("confirm_liability_bills", "确认责任险月度缴费退费账单"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("kind", "person", "entity"), name="cov_profile_uq"
                    ),
                    models.UniqueConstraint(
                        fields=("kind", "person"),
                        condition=models.Q(state="ACTIVE"),
                        name="cov_one_active",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="CoverageTask",
            fields=[
                pk(),
                ("profile", fk("payroll.coverageprofile", related_name="tasks")),
                ("action", char(12)),
                ("event_on", models.DateField()),
                ("batch_month", models.DateField()),
                ("round", char(12)),
                ("source", char(64)),
                ("source_key", char(64, unique=True)),
                ("rule_digest", char(64)),
                ("status", char(12, default="PENDING")),
                ("version", models.PositiveIntegerField(default=1)),
                ("fee_month", models.DateField(null=True)),
                ("effective_on", models.DateField(null=True)),
                ("handled_at", models.DateTimeField(null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "default_permissions": (),
                "indexes": [
                    models.Index(
                        fields=("batch_month", "round", "status"), name="cov_task_month_idx"
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("profile",),
                        condition=models.Q(status__in=("PENDING", "SUBMITTED", "FAILED")),
                        name="cov_one_open_task",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="CoverageEvidence",
            fields=[
                pk(),
                ("task", fk("payroll.coveragetask", related_name="receipts")),
                ("task_version", models.PositiveIntegerField()),
                ("actor", fk(settings.AUTH_USER_MODEL)),
                ("fingerprint", char(64)),
                ("encrypted_stage", models.BinaryField(null=True)),
                ("key_version", char(64)),
                ("storage_path", char(300, blank=True)),
                ("archive_state", char(12, default="PENDING")),
                ("outcome", char(12, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("task", "task_version", "fingerprint"), name="cov_receipt_once"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="CoverageBill",
            fields=[
                pk(),
                ("entity", fk("payroll.payrollentity")),
                ("month", models.DateField()),
                ("status", char(12, default="REVIEW")),
                ("version", models.PositiveIntegerField(default=1)),
                ("source_kind", char(12)),
                ("source_digest", char(64)),
                ("rule_digest", char(64)),
                ("roster_digest", char(64)),
                ("actor", fk(settings.AUTH_USER_MODEL, related_name="+")),
                ("confirmed_by", fk(settings.AUTH_USER_MODEL, related_name="+", null=True)),
                ("confirmed_at", models.DateTimeField(null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("entity", "month"),
                        condition=models.Q(status="CONFIRMED"),
                        name="cov_month_confirmed_once",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="CoverageBillLine",
            fields=[
                pk(),
                ("bill", fk("payroll.coveragebill", related_name="lines")),
                ("profile", fk("payroll.coverageprofile")),
                ("premium", models.DecimalField(max_digits=14, decimal_places=2)),
                ("refund", models.DecimalField(max_digits=14, decimal_places=2)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("bill", "profile"), name="cov_bill_person_once"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(premium__gte=0, refund__gte=0),
                        name="cov_bill_nonnegative",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="CoverageNotice",
            fields=[
                pk(),
                ("kind", char(12)),
                ("day", models.DateField()),
                ("code", char(48)),
                ("recipient", fk(settings.AUTH_USER_MODEL)),
                ("count", models.PositiveIntegerField()),
                ("status", char(16, default="PENDING")),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("error", char(48, blank=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("kind", "day", "code", "recipient"), name="cov_notice_once"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="CoverageOperation",
            fields=[
                pk(),
                ("actor", fk(settings.AUTH_USER_MODEL)),
                ("key_digest", char(64)),
                ("payload_digest", char(64)),
                ("kind", char(12)),
                ("action", char(32)),
                ("result", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("actor", "key_digest"), name="cov_actor_key_once"
                    )
                ],
            },
        ),
        migrations.RunSQL(
            """
        CREATE FUNCTION payroll_cov_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'immutable coverage record' USING ERRCODE = '23514'; END $$;
        CREATE TRIGGER cov_completed BEFORE UPDATE OR DELETE ON payroll_coveragetask FOR EACH ROW WHEN (OLD.status='SUCCESS') EXECUTE FUNCTION payroll_cov_immutable();
        CREATE TRIGGER cov_handled BEFORE UPDATE OR DELETE ON payroll_coverageevidence FOR EACH ROW WHEN (OLD.outcome <> '') EXECUTE FUNCTION payroll_cov_immutable();
        CREATE TRIGGER cov_confirmed BEFORE UPDATE OR DELETE ON payroll_coveragebill FOR EACH ROW WHEN (OLD.status='CONFIRMED') EXECUTE FUNCTION payroll_cov_immutable();
        CREATE TRIGGER cov_operation_log BEFORE UPDATE OR DELETE ON payroll_coverageoperation FOR EACH ROW EXECUTE FUNCTION payroll_cov_immutable();
        CREATE FUNCTION payroll_cov_bill_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP <> 'INSERT' AND EXISTS(SELECT 1 FROM payroll_coveragebill WHERE id=OLD.bill_id AND status='CONFIRMED') THEN RAISE EXCEPTION 'immutable coverage bill line' USING ERRCODE='23514'; END IF;
          IF TG_OP <> 'DELETE' AND EXISTS(SELECT 1 FROM payroll_coveragebill WHERE id=NEW.bill_id AND status='CONFIRMED') THEN RAISE EXCEPTION 'immutable coverage bill line' USING ERRCODE='23514'; END IF;
          IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW;
        END $$;
        CREATE TRIGGER cov_line_guard BEFORE INSERT OR UPDATE OR DELETE ON payroll_coveragebillline FOR EACH ROW EXECUTE FUNCTION payroll_cov_bill_line_guard();
        """,
            "DROP FUNCTION payroll_cov_bill_line_guard() CASCADE; DROP FUNCTION payroll_cov_immutable() CASCADE;",
        ),
    ]
