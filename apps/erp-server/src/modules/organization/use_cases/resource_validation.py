"""公司资源共同校验；写入使用结构锁，只读选项使用一致快照。"""

from contextlib import contextmanager

from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ..models import Organization


@contextmanager
def structure_read_snapshot():
    """GET 在同一只读快照中鉴权和查询；已有事务继续遵守结构锁协议。"""
    nested = connection.in_atomic_block
    with transaction.atomic():
        if nested:
            from ..services import lock_structure_mutation

            lock_structure_mutation()
        else:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        yield


def operation_guard(actor):
    """在结构事务或只读快照内一次读取即时权限，不跨请求缓存。"""
    from django.core.exceptions import PermissionDenied

    from modules.iam.services import business_authorization_summary, business_permissions_enabled

    if not business_permissions_enabled():
        raise PermissionDenied
    scopes = business_authorization_summary(actor, granular=True)["scopes"]

    def require(operation):
        if scopes.get("organization." + operation, "none") != "all":
            raise PermissionDenied

    return require


def active_company(company_id, *, lock=True):
    rows = Organization.objects.select_for_update() if lock else Organization.objects.all()
    company = get_object_or_404(rows, pk=company_id)
    if company.organization_type != "COMPANY" or company.status != "ACTIVE":
        raise HttpError(422, "请选择启用的公司")
    if (
        company.parent_id is not None
        or company.company_id is not None
        or Organization.objects.filter(organization_type="COMPANY").count() != 1
    ):
        raise HttpError(409, "公司结构异常，请先核实，不自动合并或猜测归属")
    return company


def check_version(resource, expected_version):
    if resource is None:
        if expected_version is not None:
            raise HttpError(422, "新建资源不接受版本号")
    elif expected_version is None:
        raise HttpError(422, "修改必须提供版本号")
    elif resource.version != expected_version:
        raise HttpError(409, "资料已更新，请重新加载后编辑")


def check_owned(resource, company):
    if resource is not None and resource.company_id != company.pk:
        raise HttpError(409, "公司归属缺失或冲突，请使用明确的升级回填清单处理")
