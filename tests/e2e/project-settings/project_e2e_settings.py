"""Offline settings, importable only by the explicit local E2E runner."""

import os
import re

from erp_server.settings.test import *  # noqa: F403

if not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", os.environ.get("POSTGRES_DB", "")):
    raise RuntimeError("Project E2E requires an isolated runner-owned database")

ALLOWED_HOSTS = ["127.0.0.1", "testserver"]
CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:4175"]
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
FEISHU_SSO_ENABLED = True
FEISHU_CLIENT_ID = "synthetic-project-e2e"
FEISHU_CLIENT_SECRET = "synthetic-not-a-real-secret"
FEISHU_ALLOWED_TENANT_KEYS = ["synthetic-project-tenant"]
FEISHU_REDIRECT_URI = "http://127.0.0.1:4175/api/v1/iam/feishu/callback"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# No external side effects are permitted in this offline acceptance process.
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
