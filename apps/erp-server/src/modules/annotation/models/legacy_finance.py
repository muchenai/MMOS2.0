"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models


class Receivable(models.Model):
    receivable_id = models.BigAutoField(primary_key=True)
    project = models.ForeignKey("Project", on_delete=models.PROTECT, related_name="receivables")
    invoice_no = models.CharField(max_length=64, blank=True)
    due_date = models.DateField(null=True, blank=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=16, default="OPEN")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "receivable"

    def __str__(self):
        return f"Receivable:{self.pk}"


class Invoice(models.Model):
    invoice_id = models.BigAutoField(primary_key=True)
    project = models.ForeignKey("Project", on_delete=models.PROTECT, related_name="invoices")
    customer = models.ForeignKey("Customer", on_delete=models.PROTECT, related_name="invoices")
    invoice_no = models.CharField(max_length=64, unique=True)
    issued_on = models.DateField(null=True, blank=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=16, default="DRAFT")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "customer_invoice"

    def __str__(self):
        return f"Invoice:{self.pk}"


class CollectionRecord(models.Model):
    collection_id = models.BigAutoField(primary_key=True)
    customer = models.ForeignKey("Customer", on_delete=models.PROTECT, related_name="collections")
    received_on = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=16, default="POSTED")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "collection_record"

    def __str__(self):
        return f"CollectionRecord:{self.pk}"


class CollectionAllocation(models.Model):
    allocation_id = models.BigAutoField(primary_key=True)
    collection = models.ForeignKey(
        CollectionRecord, on_delete=models.PROTECT, related_name="allocations"
    )
    receivable = models.ForeignKey(
        Receivable, on_delete=models.PROTECT, related_name="collection_allocations"
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "collection_allocation"
        constraints = [
            models.UniqueConstraint(
                fields=["collection", "receivable"], name="collection_receivable_uq"
            )
        ]

    def __str__(self):
        return f"CollectionAllocation:{self.pk}"


class PaymentPlan(models.Model):
    payment_plan_id = models.BigAutoField(primary_key=True)
    project = models.ForeignKey("Project", on_delete=models.PROTECT, related_name="payment_plans")
    supplier = models.ForeignKey("Supplier", on_delete=models.PROTECT, related_name="payment_plans")
    planned_on = models.DateField(null=True, blank=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=16, default="OPEN")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payment_plan"

    def __str__(self):
        return f"PaymentPlan:{self.pk}"


class Payment(models.Model):
    payment_id = models.BigAutoField(primary_key=True)
    supplier = models.ForeignKey("Supplier", on_delete=models.PROTECT, related_name="payments")
    paid_on = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=16, default="POSTED")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payment"

    def __str__(self):
        return f"Payment:{self.pk}"


class PaymentAllocation(models.Model):
    allocation_id = models.BigAutoField(primary_key=True)
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="allocations")
    payment_plan = models.ForeignKey(
        PaymentPlan, on_delete=models.PROTECT, related_name="allocations"
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payment_allocation"
        constraints = [
            models.UniqueConstraint(fields=["payment", "payment_plan"], name="payment_plan_uq")
        ]

    def __str__(self):
        return f"PaymentAllocation:{self.pk}"


class Procurement(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "procurement"

    def __str__(self):
        return f"Procurement:{self.pk}"


class ProcurementAcceptance(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "procurement_acceptance"

    def __str__(self):
        return f"ProcurementAcceptance:{self.pk}"


class CompanyContract(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "company_contract"

    def __str__(self):
        return f"CompanyContract:{self.pk}"


class ExpenseClaim(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "expense_claim"

    def __str__(self):
        return f"ExpenseClaim:{self.pk}"


class SupplierInvoice(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "supplier_invoice"

    def __str__(self):
        return f"SupplierInvoice:{self.pk}"
