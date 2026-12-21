import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import env_bool

DEBUG = False
ATTENDANCE_TEST_CLOCK_FORBIDDEN = True
ATTENDANCE_TEST_CLOCK_ENABLED = False
SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE", True)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_SECURE_HSTS_SECONDS", "0"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
SECURE_HSTS_PRELOAD = SECURE_HSTS_SECONDS > 0

_FORBIDDEN_PRODUCTION_SECRET_KEYS = {
    "",
    "change-me",
    "unsafe-development-key-change-before-production",
    "development-only-secret-key-change-before-production-123456",
}

if not SECRET_KEY or SECRET_KEY.strip() in _FORBIDDEN_PRODUCTION_SECRET_KEYS:  # noqa: F405
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be configured in production")
