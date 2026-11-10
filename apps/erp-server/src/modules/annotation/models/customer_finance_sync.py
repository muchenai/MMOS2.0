from django.db import models


class CustomerMutation(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    key = models.CharField(max_length=128)
    payload_hash = models.CharField(max_length=64)
    customer_id = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["actor", "key"], name="customer_mutation_actor_key_uq")
        ]

    def __str__(self):
        return f"CustomerMutation:{self.pk}"


class CustomerFinanceSync(models.Model):
    customer = models.ForeignKey(
        "annotation.Customer", on_delete=models.CASCADE, related_name="finance_syncs"
    )
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    customer_version = models.PositiveIntegerField()
    target_type = models.CharField(max_length=16)
    target_id = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["customer", "customer_version", "target_type", "target_id"],
                name="customer_finance_sync_target_uq",
            )
        ]

    def __str__(self):
        return f"CustomerFinanceSync:{self.pk}"


class CompanyFinanceSync(models.Model):
    company = models.ForeignKey(
        "annotation.CustomerCompany", on_delete=models.CASCADE, related_name="finance_syncs"
    )
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    company_version = models.PositiveIntegerField()
    target_type = models.CharField(max_length=16)
    target_id = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "company_version", "target_type", "target_id"],
                name="company_finance_sync_target_uq",
            )
        ]

    def __str__(self):
        return f"CompanyFinanceSync:{self.pk}"
