"""Migration-only subprocess. Its default database is always an isolated clone."""

import os
import re

from .base import *  # noqa: F403
from .base import DATABASES

target = os.environ.get("MMOS_UPGRADE_DATABASE", "")
if not re.fullmatch(r"mmos_upgrade_[0-9a-f]{32}", target):
    raise RuntimeError("An owned isolated upgrade database is required")
DATABASES["default"]["NAME"] = target
CELERY_TASK_ALWAYS_EAGER = False
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
CELERY_BEAT_SCHEDULE = {}
HR_CONTRACT_RENEWALS_ENABLED = False
HR_RENEWAL_ISSUANCE_ENABLED = False
FEISHU_RENEWAL_NOTIFICATIONS_ENABLED = False
FEISHU_TRAINING_WRITE_ENABLED = False
FEISHU_TRAINING_NOTIFICATIONS_ENABLED = False
FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED = False
FEISHU_ONBOARDING_ACTIVATION_ENABLED = False
FADADA_ONBOARDING_PROVIDER_FACTORY = ""
FADADA_APP_SECRET = ""
FEISHU_CLIENT_SECRET = ""
FEISHU_HR_APP_SECRET = ""
FEISHU_PROJECT_APP_SECRET = ""
FEISHU_FINANCE_APP_SECRET = ""
TOS_ENABLED = False
