from hashlib import sha256

from .base import *  # noqa: F403
from .base import DATABASES

DEBUG = False
HR_ONBOARDING_SIMULATION_ENABLED = True
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CELERY_TASK_ALWAYS_EAGER = True

# CI uses enterprise_erp as its base database. The test database must have a
# protected name while distinct POSTGRES_DB values retain distinct test databases.
DATABASES["default"]["TEST"] = {
    "NAME": f"test_mmos_granular_{sha256(DATABASES['default']['NAME'].encode()).hexdigest()[:20]}"
}

# Existing suites represent historical workflows; rev7 tests explicitly override this.
PROJECT_FLOW_REVISION = 1
