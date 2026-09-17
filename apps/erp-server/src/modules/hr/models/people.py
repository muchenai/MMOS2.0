from django.db import models


class Person(models.Model):
    person_id = models.BigAutoField(primary_key=True)
    employee_no = models.CharField(max_length=64, unique=True, null=True, blank=True)
    name = models.CharField(max_length=128)
    person_type = models.CharField(max_length=32, default="INTERNAL")
    organization = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="people",
    )
    position = models.ForeignKey(
        "organization.Position",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="people",
    )
    manager = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="direct_reports"
    )
    employment_type = models.CharField(max_length=32, default="FULL_TIME")
    job_level = models.CharField(max_length=32, blank=True, default="")
    hire_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    work_location = models.CharField(max_length=128, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "person"
        permissions = [("manage_people", "维护最小人员资料")]

    def __str__(self):
        return f"{self.employee_no or 'NO-EMPLOYEE-NO'} {self.name}"


class EmploymentAssignment(models.Model):
    assignment_id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="assignments")
    organization = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    position = models.ForeignKey(
        "organization.Position", null=True, blank=True, on_delete=models.PROTECT
    )
    manager = models.ForeignKey(
        Person, null=True, blank=True, on_delete=models.PROTECT, related_name="managed_assignments"
    )
    employment_type = models.CharField(max_length=32, default="FULL_TIME")
    job_level = models.CharField(max_length=32, blank=True, default="")
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    is_primary = models.BooleanField(default=True)
    status = models.CharField(max_length=16, default="ACTIVE")
    source_change_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "employment_assignment"

    def __str__(self):
        return f"{self.person_id} {self.effective_from}"
