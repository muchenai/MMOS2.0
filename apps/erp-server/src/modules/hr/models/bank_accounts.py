"""人员银行账户的结构化来源记录。

银行卡号只以 Fernet 密文保存，重复归并使用不可逆 lookup digest。原入职资料
JSON 仍是来源证据，不在迁移中覆盖或删除。
"""

from django.db import models


class PersonBankAccount(models.Model):
    class State(models.TextChoices):
        VERIFIED = "VERIFIED", "已核对"
        NEEDS_REVIEW = "NEEDS_REVIEW", "待核对"

    account_id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT, related_name="bank_accounts")
    account_number_ciphertext = models.TextField()
    account_number_key_version = models.CharField(max_length=64)
    account_number_digest = models.CharField(max_length=64)
    account_number_last4 = models.CharField(max_length=4, blank=True)
    bank_name = models.CharField(max_length=200, blank=True)
    branch_name = models.CharField(max_length=300, blank=True)
    is_payroll_card = models.BooleanField(default=False)
    state = models.CharField(max_length=16, choices=State.choices, default=State.VERIFIED)
    conflict_reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_person_bank_account"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["person", "account_number_digest"],
                name="hr_person_bank_account_identity_uq",
            ),
            models.UniqueConstraint(
                fields=["person"],
                condition=models.Q(is_payroll_card=True),
                name="hr_person_unique_payroll_card_uq",
            ),
        ]
        indexes = [models.Index(fields=["person", "state"], name="hr_person_bank_acct_person_idx")]

    def __str__(self):
        return f"PersonBankAccount:{self.pk}"


class PersonBankAccountSource(models.Model):
    account = models.ForeignKey(PersonBankAccount, on_delete=models.PROTECT, related_name="sources")
    source_type = models.CharField(max_length=32)
    source_record_key = models.CharField(max_length=192)
    bank_name = models.CharField(max_length=200, blank=True)
    branch_name = models.CharField(max_length=300, blank=True)
    attachment_reference = models.CharField(max_length=500, blank=True)
    observed_at = models.DateTimeField()
    value_digest = models.CharField(max_length=64)
    conflict_reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "hr_person_bank_account_source"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["account", "source_type", "source_record_key"],
                name="hr_person_bank_source_key_uq",
            )
        ]
        indexes = [
            models.Index(
                fields=["source_type", "source_record_key"],
                name="hr_person_bank_src_lookup_idx",
            )
        ]

    def __str__(self):
        return f"PersonBankAccountSource:{self.pk}"
