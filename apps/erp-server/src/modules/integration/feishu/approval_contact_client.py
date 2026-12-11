"""审批通讯录读取复用稳定标识解析，使用审批链路的有限重试错误分类。"""

from django.views.decorators.debug import sensitive_variables

from .approval_client import ApprovalReadError, FeishuApprovalClient
from .apps import approval_app, approval_app_for_id
from .contact_client import FeishuContactClient


class FeishuApprovalContactClient(FeishuContactClient):
    def __init__(self, transport=None, *, app_id=None):
        app = approval_app_for_id(app_id) if app_id is not None else approval_app()
        super().__init__(transport, app=app)

    @sensitive_variables()
    def _json(self, client, method, url, **kwargs):
        if not self.app.app_id or not self.app.app_secret:
            raise ApprovalReadError("approval_read_not_configured")
        return FeishuApprovalClient(transport=self.transport)._json(client, method, url, **kwargs)
