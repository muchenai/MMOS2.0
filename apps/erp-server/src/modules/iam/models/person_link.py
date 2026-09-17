from django.conf import settings
from django.db import models


class UserPersonLink(models.Model):
    """人工显式绑定；不是飞书登录自动匹配或创建人员的路径。"""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    person = models.OneToOneField("hr.Person", on_delete=models.PROTECT)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_person_links"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        permissions = [("manage_person_links", "显式关联用户与人员")]

    def __str__(self):
        return f"UserPersonLink:{self.pk}"
