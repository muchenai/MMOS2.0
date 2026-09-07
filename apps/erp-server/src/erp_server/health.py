import logging
from uuid import uuid4

from django.core.cache import caches
from django.db import connections
from django.http import JsonResponse
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)


def _database_ready() -> bool:
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        logger.exception("Database readiness check failed")
        return False
    return True


def _cache_ready() -> bool:
    cache = caches["default"]
    key = f"health:ready:{uuid4().hex}"
    try:
        cache.set(key, "ok", timeout=5)
        ready = cache.get(key) == "ok"
        cache.delete(key)
    except Exception:
        logger.exception("Cache readiness check failed")
        return False
    return ready


@require_GET
def live(request):
    return JsonResponse({"status": "ok", "service": "erp-server"})


@require_GET
def ready(request):
    checks = {
        "database": _database_ready(),
        "cache": _cache_ready(),
    }
    is_ready = all(checks.values())
    return JsonResponse(
        {
            "status": "ok" if is_ready else "unavailable",
            "service": "erp-server",
            "checks": {name: "ok" if value else "unavailable" for name, value in checks.items()},
        },
        status=200 if is_ready else 503,
    )
