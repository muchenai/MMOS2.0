"""退役 JSON 写协议；保留公开 503 拒写入口，不执行外部读取或写入。"""

from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.iam.models import User


def _retired(actor):
    from modules.iam.services import interactive_login_forbidden

    user = User.objects.filter(pk=getattr(actor, "pk", None), is_active=True).first()
    if not user or interactive_login_forbidden(user.pk):
        raise PermissionDenied
    raise HttpError(503, "旧通讯录 JSON 写入口已停用，结构化预览和确认尚未开放")


def request_directory_sync(actor, *, enqueue=True):
    _retired(actor)


def build_directory_preview(batch_id):
    # 已排队的旧任务也不能继续创建快照或写历史批次。
    raise HttpError(503, "旧通讯录预检任务已停用")


def confirm_directory_accounts(actor, batch_id):
    _retired(actor)


def confirm_directory_batch(actor, batch_id):
    _retired(actor)


def resolve_directory_item(
    actor, batch_id, open_id, *, action, department_id=None, position_id=None, position_name=None
):
    _retired(actor)


def resolve_directory_department(actor, batch_id, external_id, *, action, organization_id=None):
    _retired(actor)
