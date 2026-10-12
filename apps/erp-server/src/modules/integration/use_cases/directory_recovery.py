"""已确认任务的有限重投/崩溃恢复；不重跑成功项、不自动重试永久业务冲突。"""

from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from ..models import DirectoryImportConfirmation
from .directory_confirmation import enqueue_directory_import


def recover_directory_imports(*, stale_seconds=300, limit=100):
    if (
        type(stale_seconds) is not int
        or stale_seconds < 120
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise ValueError("Invalid import recovery bounds")
    if not getattr(settings, "FEISHU_DIRECTORY_IMPORT_ENABLED", False):
        return 0
    now = timezone.now()
    rows = list(
        DirectoryImportConfirmation.objects.filter(
            active=True,
            enqueue_attempts__lt=4,
            updated_at__lt=now - timedelta(seconds=stale_seconds),
        )
        .filter(
            Q(batch__status="CONFIRMED", worker_token__isnull=True)
            | Q(batch__status="RUNNING", lease_until__lte=now)
        )
        .order_by("updated_at")
        .values_list("pk", flat=True)[:limit]
    )
    for pk in rows:
        enqueue_directory_import(pk)
    return len(rows)
