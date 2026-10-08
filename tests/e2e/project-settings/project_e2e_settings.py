"""Offline settings, importable only by the explicit local E2E runner."""

import os
import re

from erp_server.settings.test import *  # noqa: F403

if not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", os.environ.get("POSTGRES_DB", "")):
    raise RuntimeError("Project E2E requires an isolated runner-owned database")

ALLOWED_HOSTS = ["127.0.0.1", "testserver"]
E2E_ORIGIN = "http://127.0.0.1:" + os.environ["PROJECT_E2E_FRONTEND_PORT"]
CSRF_TRUSTED_ORIGINS = [E2E_ORIGIN]
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
FEISHU_SSO_ENABLED = True
FEISHU_CLIENT_ID = "synthetic-project-e2e"
FEISHU_CLIENT_SECRET = "synthetic-not-a-real-secret"
FEISHU_ALLOWED_TENANT_KEYS = ["synthetic-project-tenant"]
FEISHU_REDIRECT_URI = E2E_ORIGIN + "/api/v1/iam/feishu/callback"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# No external side effects are permitted in this offline acceptance process.
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
