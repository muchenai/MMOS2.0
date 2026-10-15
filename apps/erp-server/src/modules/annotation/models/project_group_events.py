import uuid

from django.db import models


class ProjectGroupApprovalEvent(models.Model):
    """Only manual ordinary approvals emitted after this feature's installation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.OneToOneField(
        "annotation.ProjectInitiationRequest", on_delete=models.PROTECT
    )
    project = models.OneToOneField("annotation.Project", on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    approval_round = models.PositiveIntegerField()
    snapshot = models.JSONField()
    group_delivery_attempts = models.PositiveIntegerField(default=0)
    group_delivery_last_at = models.DateTimeField(null=True)
    group_delivered_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
