"""Offline settings, importable only by the explicit local E2E runner."""

import os
import re
from pathlib import Path

from erp_server.settings.test import *  # noqa: F403
from output_protocol import install as install_output_protocol

if not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", os.environ.get("POSTGRES_DB", "")):
    raise RuntimeError("Project E2E requires an isolated runner-owned database")

if os.environ.get("PROJECT_E2E_FLOW_REVISION", "1") not in {"1", "7"}:
    raise RuntimeError("PROJECT_E2E_FLOW_REVISION must be 1 or 7")
PROJECT_FLOW_REVISION = int(os.environ.get("PROJECT_E2E_FLOW_REVISION", "1"))

ALLOWED_HOSTS = ["127.0.0.1", "testserver"]
E2E_ORIGIN = "http://127.0.0.1:" + os.environ["PROJECT_E2E_FRONTEND_PORT"]
CSRF_TRUSTED_ORIGINS = [E2E_ORIGIN]
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
FEISHU_SSO_ENABLED = True
FEISHU_CLIENT_ID = "synthetic-project-e2e"
FEISHU_CLIENT_SECRET = "synthetic-not-a-real-secret"
# Deliberate same-app fixture: business credentials must still be explicit.
FEISHU_PROJECT_APP_ID = "synthetic-project-e2e"
FEISHU_PROJECT_APP_SECRET = "synthetic-not-a-real-secret"
FEISHU_ALLOWED_TENANT_KEYS = ["synthetic-project-tenant"]
FEISHU_REDIRECT_URI = E2E_ORIGIN + "/api/v1/iam/feishu/callback"
archive_media = Path(os.environ.get("PROJECT_E2E_ARCHIVE_MEDIA_ROOT", ""))
fixture_directory = Path(os.environ["PROJECT_E2E_FIXTURES"]).resolve().parent
if (
    not archive_media.is_absolute()
    or archive_media.is_symlink()
    or archive_media.resolve() != fixture_directory / "media"
    or fixture_directory.name != os.environ["POSTGRES_DB"]
):
    raise RuntimeError("Archive media requires this runner's owned absolute directory")
MEDIA_ROOT = archive_media
LEGACY_MEDIA_ROOT = str(archive_media)
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# No external side effects are permitted in this offline acceptance process.
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"

# Isolated acceptance executes the real committed Celery entry points synchronously.
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

install_output_protocol()

FEISHU_PROJECT_GROUPS_ENABLED = True  # Fake external protocol, owned runner only.
INSTALLED_APPS = [
    *INSTALLED_APPS,  # noqa: F405
    "attendance_fixture.AttendanceE2EConfig",
    "group_protocol.GroupProtocolConfig",
]

# Explicit opt-in acceptance uses synthetic source identities and never calls Feishu.
if os.environ.get("PROJECT_E2E_FINANCE_APPROVALS") == "1":
    FEISHU_FINANCE_APP_ID = "cli_synthetic_finance"
    FEISHU_FINANCE_APP_SECRET = "synthetic-unused-finance-secret"
    FEISHU_FINANCE_APPROVAL_TENANT_KEY = "synthetic-project-tenant"
    FEISHU_FINANCE_APPROVAL_DEFINITIONS = {
        kind: f"synthetic-{kind.lower()}"
        for kind in (
            "PROJECT_PAYMENT",
            "EXPENSE_CLAIM",
            "CORPORATE_PAYMENT",
            "LOAN_REQUEST",
        )
    }
    FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {}
    FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED = False
