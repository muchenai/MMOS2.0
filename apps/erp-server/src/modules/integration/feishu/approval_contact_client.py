"""审批通讯录读取复用稳定标识解析，使用审批链路的有限重试错误分类。"""

from django.views.decorators.debug import sensitive_variables

from .approval_client import FeishuApprovalClient
from .contact_client import FeishuContactClient


class FeishuApprovalContactClient(FeishuContactClient):
    @sensitive_variables()
    def _json(self, client, method, url, **kwargs):
        return FeishuApprovalClient(transport=self.transport)._json(client, method, url, **kwargs)
