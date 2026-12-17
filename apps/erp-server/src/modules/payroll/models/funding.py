"""备资快照与按收件人去重的待办；不依赖工资草稿或考勤周期。"""

from django.db import models


class FundingEstimate(models.Model):
    month = models.DateField()
    version = models.PositiveIntegerField()
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    request_key = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)
    # 只存计算取值与来源，不拷贝卡证、手机号、姓名或原始上传表。
    evidence = models.JSONField()
    summary = models.JSONField()

    class Meta:
        default_permissions = ()
        permissions = [
            ("view_funding_estimates", "查看薪资备资预估"),
            ("generate_funding_estimates", "生成薪资备资预估快照"),
            ("export_funding_estimates", "导出薪资备资预估汇总"),
            ("export_salary_approval_attachment", "导出飞书薪资审批核对附件"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["month", "version"], name="fund_est_month_version"),
            models.UniqueConstraint(
                fields=["actor", "month", "request_key"], name="fund_est_request"
            ),
        ]

    def __str__(self):
        return f"FundingEstimate:{self.month:%Y-%m}:v{self.version}"


class FundingNotice(models.Model):
    class Kind(models.TextChoices):
        ESTIMATE = "ESTIMATE", "生成备资预估"
        APPROVAL = "APPROVAL", "回填飞书终审并锁账"

    class State(models.TextChoices):
        PENDING = "PENDING", "待发送"
        SENT = "SENT", "已发送"
        FAILED = "FAILED", "发送失败"
        REVOKED = "REVOKED", "授权已撤回或待办已过期"

    month = models.DateField()
    recipient = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind)
    digest = models.CharField(max_length=64, blank=True)
    state = models.CharField(max_length=10, choices=State, default=State.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    failure_code = models.CharField(max_length=48, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["recipient", "kind", "month", "digest"], name="fund_notice_target"
            ),
        ]

    def __str__(self):
        return f"FundingNotice:{self.pk}:{self.kind}"
