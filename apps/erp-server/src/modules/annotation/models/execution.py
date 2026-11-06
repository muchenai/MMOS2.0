"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models


class ExternalWorkSubject(models.Model):
    class SubjectType(models.TextChoices):
        PART_TIME_PERSON = "PART_TIME_PERSON", "外部兼职"
        SUPPLIER_PERSON = "SUPPLIER_PERSON", "供应商人员"
        UNKNOWN_EXTERNAL_PERSON = "UNKNOWN_EXTERNAL_PERSON", "待核实外部个人"

    class IdentityStatus(models.TextChoices):
        UNVERIFIED = "UNVERIFIED", "未核实"
        VERIFIED = "VERIFIED", "已核实"
        MERGED = "MERGED", "已合并"

    subject_code = models.CharField(max_length=64, unique=True)
    subject_type = models.CharField(max_length=32, choices=SubjectType.choices)
    supplier = models.ForeignKey(
        "Supplier",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="external_subjects",
    )
    external_ref = models.CharField(max_length=128, blank=True)
    display_name = models.CharField(max_length=128)
    contact_info = models.CharField(max_length=256, blank=True)
    identity_status = models.CharField(
        max_length=32, choices=IdentityStatus.choices, default=IdentityStatus.UNVERIFIED
    )
    source_system = models.CharField(max_length=64, blank=True)
    source_record_key = models.CharField(max_length=256, blank=True)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    merged_into = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="merged_subjects"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [
            ("manage_external_people", "维护外部产出人员"),
            ("view_external_people", "查看外部人员档案"),
            ("verify_external_person", "核实外部人员身份"),
            ("merge_external_people", "合并外部人员档案"),
            ("split_external_person", "拆分外部人员档案"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["supplier", "external_ref"],
                condition=~models.Q(external_ref=""),
                name="annotation_external_supplier_ref_uq",
            )
        ]

    def __str__(self):
        return f"{self.subject_code}: {self.display_name}"


class ProjectMember(models.Model):
    class MemberType(models.TextChoices):
        INTERNAL = "INTERNAL", "内部人员"
        EXTERNAL = "EXTERNAL", "外部人员"

    project = models.ForeignKey(
        "Project", null=True, blank=True, on_delete=models.PROTECT, related_name="members"
    )
    member_type = models.CharField(max_length=16, choices=MemberType.choices)
    person = models.ForeignKey(
        "hr.Person", null=True, blank=True, on_delete=models.PROTECT, related_name="project_members"
    )
    external_subject = models.ForeignKey(
        ExternalWorkSubject,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="project_members",
    )
    project_role = models.CharField(max_length=32)
    work_type = models.CharField(max_length=32)
    joined_at = models.DateTimeField()
    exited_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=32)
    name_snapshot = models.CharField(max_length=128)
    employee_no_snapshot = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        member_type="INTERNAL",
                        person_id__isnull=False,
                        external_subject__isnull=True,
                    )
                    | models.Q(
                        member_type="EXTERNAL",
                        person_id__isnull=True,
                        external_subject__isnull=False,
                    )
                ),
                name="annotation_member_identity_ck",
            ),
            models.UniqueConstraint(
                fields=["project", "person"],
                condition=models.Q(
                    member_type="INTERNAL",
                    status="ACTIVE",
                    exited_at__isnull=True,
                ),
                name="annotation_active_project_person_uq",
            ),
        ]

    def __str__(self):
        return f"ProjectMember:{self.pk}"


class ProjectWorkRecord(models.Model):
    work_record_id = models.BigAutoField(primary_key=True)
    project_member = models.ForeignKey(
        ProjectMember, on_delete=models.PROTECT, related_name="work_records"
    )
    project = models.ForeignKey(
        "Project", null=True, blank=True, on_delete=models.PROTECT, related_name="work_records"
    )
    subproject_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    work_date = models.DateField(db_index=True)
    state_segment_no = models.PositiveSmallIntegerField(default=1)
    project_role = models.CharField(max_length=32)
    work_type = models.CharField(max_length=32)
    pricing_type = models.CharField(max_length=32)
    unit = models.CharField(max_length=32)
    attendance_hours = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    settlement_hours = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    target_quantity = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    output_quantity = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    effective_quantity = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    sampled_quantity = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    rework_quantity = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    output_value = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    excellent_performance_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    trial_cost_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    review_status = models.CharField(max_length=32, default="PENDING")
    reviewed_by_id = models.BigIntegerField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    source_system = models.CharField(max_length=64, blank=True)
    source_record_key = models.CharField(max_length=256, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_system", "source_record_key"],
                condition=~models.Q(source_record_key=""),
                name="annotation_work_source_uq",
            )
        ]

    def __str__(self):
        return f"ProjectWorkRecord:{self.pk}"
