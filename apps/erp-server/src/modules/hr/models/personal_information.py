from django.db import models


class PersonInformationChange(models.Model):
    """Approved profile fields and prior values, retaining the exact execution evidence."""

    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    evidence = models.OneToOneField("integration.ApprovalEvidence", on_delete=models.PROTECT)
    source_key = models.CharField(max_length=64, unique=True)
    employee_no = models.CharField(max_length=64)
    approved_at = models.DateTimeField()
    before = models.JSONField(default=dict)
    values = models.JSONField(default=dict)
    bank_source = models.ForeignKey(
        "hr.PersonBankAccountSource", null=True, on_delete=models.PROTECT
    )
    review_required = models.BooleanField(default=False)

    class Meta:
        default_permissions = ()
        indexes = [models.Index(fields=["person", "approved_at"], name="hr_info_change_person_idx")]

    def __str__(self):
        return f"PersonInformationChange:{self.pk}"
