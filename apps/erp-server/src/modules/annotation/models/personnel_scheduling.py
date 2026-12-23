"""Durable per-person scheduling requests; domain transitions live in use cases."""

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField, RangeOperators
from django.db import models
from django.utils import timezone

EXECUTED_SECONDMENT_STATUSES = ("ACTIVE", "RETURNED", "ENDED")
EFFECTIVE_SECONDMENT_STATUSES = ("CONFIRMED", *EXECUTED_SECONDMENT_STATUSES)


class PersonnelScheduleRequest(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    request_key = models.CharField(max_length=128)
    missing_results = models.JSONField(default=dict)
    action = models.CharField(max_length=32)
    fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        permissions = [
            ("read_personnel_schedule", "查看人员调配"),
            ("release_personnel_schedule", "人员预释放"),
            ("request_personnel_schedule", "发起人员调配"),
            ("confirm_personnel_schedule", "确认人员调配"),
            ("change_personnel_schedule", "修改取消人员调配"),
            ("return_personnel_schedule", "归还借调人员"),
            ("leave_personnel_schedule", "安排人员调休"),
            ("extract_personnel_schedule", "提取调休人员"),
            ("recheck_personnel_schedule", "补办复核人员调配"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["actor", "request_key"], name="schedule_actor_key_uq")
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class PersonnelScheduleItem(models.Model):
    request = models.ForeignKey(
        PersonnelScheduleRequest, on_delete=models.PROTECT, related_name="items"
    )
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    status = models.CharField(max_length=24, default="PENDING")
    version = models.PositiveIntegerField(default=0)
    result = models.JSONField(default=dict)
    error_code = models.CharField(max_length=64, blank=True)
    represented_pm = models.ForeignKey(
        "hr.Person", null=True, on_delete=models.PROTECT, related_name="represented_schedule_items"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request", "person"], name="schedule_request_person_uq")
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class PersonnelArrangement(models.Model):
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    manager = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="managed_arrangements"
    )
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    kind = models.CharField(max_length=24)
    status = models.CharField(max_length=24, default="PENDING")
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True)
    version = models.PositiveIntegerField(default=0)
    source = models.JSONField(default=dict)
    leave_record = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    occupies_leave = models.BooleanField(default=False)
    rest_mode = models.CharField(max_length=16, blank=True, default="")
    resolution_kind = models.CharField(max_length=32, blank=True, default="")
    restored_on = models.DateField(null=True, blank=True)
    restoration_evidence = models.ForeignKey(
        "PersonnelScheduleEvidence", null=True, blank=True, on_delete=models.PROTECT
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_on__isnull=True)
                | models.Q(ends_on__gte=models.F("starts_on")),
                name="schedule_dates_valid",
            ),
            ExclusionConstraint(
                name="schedule_secondment_no_overlap",
                expressions=[
                    ("person", RangeOperators.EQUAL),
                    (
                        models.Func(
                            "starts_on",
                            "ends_on",
                            models.Value("[]"),
                            function="DATERANGE",
                            output_field=DateRangeField(),
                        ),
                        RangeOperators.OVERLAPS,
                    ),
                ],
                condition=models.Q(kind="SECONDMENT", status__in=EFFECTIVE_SECONDMENT_STATUSES),
            ),
            models.UniqueConstraint(
                fields=["leave_record"],
                condition=models.Q(occupies_leave=True),
                name="schedule_leave_claim_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(occupies_leave=False) | models.Q(leave_record__isnull=False),
                name="schedule_leave_claim_required",
            ),
            models.CheckConstraint(
                condition=~models.Q(kind="LEAVE", rest_mode="DIRECT")
                | models.Q(ends_on__isnull=True),
                name="schedule_direct_rest_open_ended",
            ),
            models.CheckConstraint(
                condition=~models.Q(kind="LEAVE", rest_mode="PLANNED")
                | models.Q(ends_on__isnull=False),
                name="schedule_planned_rest_requires_end",
            ),
        ]

    def __str__(self):
        return f"PersonnelArrangement:{self.pk}"


class PersonnelScheduleEvidence(models.Model):
    source_system = models.CharField(max_length=64)
    source_key = models.CharField(max_length=255)
    source_version = models.CharField(max_length=128)
    snapshot = models.JSONField(default=dict)
    verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_system", "source_key", "source_version"],
                name="schedule_source_version_uq",
            )
        ]

    def __str__(self):
        return f"PersonnelScheduleEvidence:{self.pk}"


class PersonnelManagementPeriod(models.Model):
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    manager = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="personnel_management_periods"
    )
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True)
    classification = models.CharField(
        max_length=16,
        choices=[("UNKNOWN", "待核实"), ("FULL_TIME", "全职"), ("INTERN", "实习生")],
        default="UNKNOWN",
    )
    evidence = models.ForeignKey(PersonnelScheduleEvidence, on_delete=models.PROTECT)
    confirmed_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    confirmed_at = models.DateTimeField(auto_now_add=True)
    superseded_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_on__isnull=True)
                | models.Q(ends_on__gte=models.F("starts_on")),
                name="management_period_dates_valid",
            )
        ]

    def __str__(self):
        return f"PersonnelManagementPeriod:{self.pk}"


class SchedulingProjectManagerPeriod(models.Model):
    superseded_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(default=timezone.now)
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    manager = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True)
    evidence = models.ForeignKey(PersonnelScheduleEvidence, on_delete=models.PROTECT)
    confirmed_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    version = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_on__isnull=True)
                | models.Q(ends_on__gte=models.F("starts_on")),
                name="schedule_pm_period_dates_valid",
            )
        ]

    def __str__(self):
        return f"SchedulingProjectManagerPeriod:{self.pk}"


class PersonnelOutputObservation(models.Model):
    """One publication revision, retained independently of cascading source deletes."""

    evidence = models.OneToOneField(PersonnelScheduleEvidence, on_delete=models.PROTECT)
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    source_key = models.CharField(max_length=255)
    person_id = models.BigIntegerField(null=True, db_index=True)
    work_date = models.DateField()
    current = models.BooleanField(default=True)
    processed = models.BooleanField(default=False)
    processing_version = models.PositiveIntegerField(default=1)
    reason = models.CharField(max_length=64, blank=True)
    previous_person_id = models.BigIntegerField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_key"],
                condition=models.Q(current=True),
                name="schedule_current_output_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["person_id", "current", "work_date"], name="schedule_output_person_day"
            )
        ]

    def __str__(self):
        return f"PersonnelOutputObservation:{self.pk}"


class PersonnelOutputCase(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    person_id = models.BigIntegerField(null=True, db_index=True)
    manager_id = models.BigIntegerField(null=True)
    using_pm_id = models.BigIntegerField(null=True)
    reason = models.CharField(max_length=64)
    starts_on = models.DateField()
    ends_on = models.DateField()
    closed_at = models.DateTimeField(null=True)
    observations = models.ManyToManyField(PersonnelOutputObservation, related_name="cases")

    def __str__(self):
        return f"PersonnelOutputCase:{self.pk}"


class PersonnelScheduleEvent(models.Model):
    item = models.ForeignKey(
        PersonnelScheduleItem, null=True, on_delete=models.PROTECT, related_name="events"
    )
    actor = models.ForeignKey("iam.User", null=True, on_delete=models.PROTECT)
    represented_pm = models.ForeignKey("hr.Person", null=True, on_delete=models.PROTECT)
    event_key = models.CharField(max_length=128, unique=True)
    action = models.CharField(max_length=32)
    payload = models.JSONField(default=dict)
    delivery_status = models.CharField(max_length=16, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"PersonnelScheduleEvent:{self.pk}"


class PersonnelScheduleDigest(models.Model):
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    business_day = models.DateField()
    status = models.CharField(max_length=16, default="PENDING")
    queued_at = models.DateTimeField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    sent_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["person", "business_day"], name="schedule_digest_person_day_uq"
            )
        ]

    def __str__(self):
        return f"PersonnelScheduleDigest:{self.pk}"


class PersonnelScheduleNotice(models.Model):
    event = models.ForeignKey(
        PersonnelScheduleEvent, related_name="notices", on_delete=models.PROTECT
    )
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    title = models.CharField(max_length=220)
    target_url = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True)
    digest = models.ForeignKey(
        PersonnelScheduleDigest, related_name="notices", null=True, on_delete=models.PROTECT
    )
    queued_at = models.DateTimeField(null=True)
    status = models.CharField(max_length=16, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "person"], name="schedule_notice_recipient_uq")
        ]

    def __str__(self):
        return f"PersonnelScheduleNotice:{self.pk}"


class PersonnelScheduleExecution(models.Model):
    failure_count = models.PositiveIntegerField(default=0)
    operation = models.CharField(max_length=32)
    subject_id = models.BigIntegerField()
    version = models.PositiveIntegerField()
    status = models.CharField(max_length=16, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["operation", "subject_id", "version"], name="schedule_execution_uq"
            )
        ]

    def __str__(self):
        return f"{self.operation}:{self.subject_id}:{self.version}"
