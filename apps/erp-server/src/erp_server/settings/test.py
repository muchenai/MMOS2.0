import os
from hashlib import sha256
from urllib.parse import urlsplit, urlunsplit

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import CACHES, DATABASES, MEDIA_ROOT

DEBUG = False
HR_ONBOARDING_ENABLED = False
HR_ONBOARDING_SIMULATION_ENABLED = True
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CELERY_TASK_ALWAYS_EAGER = True
# Formula-source tests must exercise the guarded default path. Tests that cover
# calculated-sheet reads explicitly enable this setting in their own fixture.
FEISHU_CALCULATED_SHEET_READ_ENABLED = False
# Existing person-link/HR tests explicitly drive manual previews or enable auto-link per test.
FEISHU_PERSON_AUTO_LINK_ENABLED = False

# CI uses enterprise_erp as its base database. The test database must have a
# protected name while distinct POSTGRES_DB values retain distinct test databases.
DATABASES["default"]["TEST"] = {
    "NAME": f"test_mmos_granular_{sha256(DATABASES['default']['NAME'].encode()).hexdigest()[:20]}"
}

# Existing suites represent historical workflows; rev7 tests explicitly override this.
PROJECT_FLOW_REVISION = 1
PROJECT_UNIFIED_INITIATION_ENABLED = False

# pytest-xdist workers get their own test database (pytest-django adds a _gwN suffix) but
# would share one Redis server and media directory. cache.clear() is FLUSHDB, and every
# worker's database numbers rows from 1, so a shared cache lets workers wipe or read each
# other's locks, limits and cached values. Give each worker its own Redis database, after
# the application's 0-2, and its own media directory. Redis has 16 databases by default.
XDIST_MAX_WORKERS = 8
XDIST_FIRST_REDIS_DB = 8
_xdist_worker = os.getenv("PYTEST_XDIST_WORKER")
if _xdist_worker:
    _index = _xdist_worker.removeprefix("gw")
    if not _index.isdigit() or int(_index) >= XDIST_MAX_WORKERS:
        raise ImproperlyConfigured(
            f"Run at most {XDIST_MAX_WORKERS} pytest-xdist workers so each gets its own "
            f"Redis database; worker {_xdist_worker!r} has none (use -n {XDIST_MAX_WORKERS})"
        )
    _cache = urlsplit(CACHES["default"]["LOCATION"])
    CACHES["default"]["LOCATION"] = urlunsplit(
        _cache._replace(path=f"/{XDIST_FIRST_REDIS_DB + int(_index)}")
    )
    MEDIA_ROOT = MEDIA_ROOT / "xdist" / _xdist_worker
