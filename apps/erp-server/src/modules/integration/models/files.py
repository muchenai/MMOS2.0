"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models


class FileObject(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "file_object"

    def __str__(self):
        return f"FileObject:{self.pk}"


class BusinessAttachment(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "business_attachment"

    def __str__(self):
        return f"BusinessAttachment:{self.pk}"
