"""Official candidate provenance and the shared MCE number ledger."""

from django.db import models
from django.db.models import Q


class CandidateSourceRecord(models.Model):
    class Disposition(models.TextChoices):
        INTERNAL = "internal", "内部候选"
        EXTERNAL = "external", "外部分流待处理"
        REVIEW = "review", "待核对"

    source = models.CharField(max_length=64)
    record_id = models.CharField(max_length=128)
    candidate = models.OneToOneField(
        "hr.Candidate", null=True, on_delete=models.PROTECT, related_name="formal_source"
    )
    last_batch = models.PositiveBigIntegerField(default=0)
    source_modified_ms = models.PositiveBigIntegerField(null=True)
    mapping_version = models.PositiveIntegerField(default=1)
    snapshot = models.JSONField(default=dict)
    disposition = models.CharField(max_length=12, choices=Disposition.choices)
    issues = models.JSONField(default=list)
    read_issue = models.CharField(max_length=64, blank=True)
    last_success_at = models.DateTimeField(null=True)
    number_verified_at = models.DateTimeField(null=True)
    number_scope_digest = models.CharField(max_length=64, blank=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["source", "record_id"], name="candidate_formal_source_uq"
            )
        ]
        indexes = [models.Index(fields=["source", "id"], name="candidate_source_refresh_idx")]

    def __str__(self):
        return f"CandidateSourceRecord:{self.pk}"


class CandidateNumberCounter(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    high_water = models.PositiveBigIntegerField(default=0)
    inventory_digest = models.CharField(max_length=64, blank=True)
    inventory_reference = models.CharField(max_length=128, blank=True)
    initialized_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="candidate_number_counter_one")
        ]

    def __str__(self):
        return f"CandidateNumberCounter:{self.pk}"


class CandidateNumberReservation(models.Model):
    employee_no = models.CharField(max_length=64, unique=True)
    sequence = models.PositiveBigIntegerField(unique=True)
    # A verified stable key can reserve a number before a candidate has entered MMOS.
    source_key = models.CharField(max_length=255, null=True, unique=True)
    person = models.ForeignKey("hr.Person", null=True, on_delete=models.PROTECT, related_name="+")
    ownership_review = models.JSONField(default=dict, blank=True)
    reserved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"CandidateNumberReservation:{self.pk}"
