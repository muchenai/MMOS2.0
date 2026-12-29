import json
import os
from pathlib import Path

from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured

from erp_server.runtime_metadata import release_revision

from .project_app import load_project_app_config
from .tos import load_tos_config


def env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        raise ImproperlyConfigured(f"{name}_invalid") from None


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


def env_object(name: str) -> dict:
    try:
        value = json.loads(os.getenv(name, "{}"))
    except (ValueError, RecursionError):
        raise ImproperlyConfigured(f"{name}_invalid") from None
    if not isinstance(value, dict):
        raise ImproperlyConfigured(f"{name}_invalid")
    return value


def env_optional_positive_int(name: str) -> int | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    if not raw.isdigit() or int(raw) <= 0:
        raise ImproperlyConfigured(f"{name}_invalid")
    return int(raw)


BASE_DIR = Path(__file__).resolve().parents[3]
MMOS_RELEASE_REVISION = release_revision(BASE_DIR)

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "unsafe-development-key-change-before-production")
# Purpose-specific keys are supplied by the operator. Missing configuration keeps
# source ingestion available and fails protected identity processing observably.
PART_TIME_IDENTITY_ENCRYPTION_KEYS = env_object("PART_TIME_IDENTITY_ENCRYPTION_KEYS")
PART_TIME_IDENTITY_ACTIVE_KEY = os.getenv("PART_TIME_IDENTITY_ACTIVE_KEY", "")
PART_TIME_IDENTITY_LOOKUP_KEY = os.getenv("PART_TIME_IDENTITY_LOOKUP_KEY", "")
# Person bank accounts use a separate purpose key. Missing keys keep legacy
# source projection available but prevent writing a structured account record.
HR_BANK_ACCOUNT_ENCRYPTION_KEYS = env_object("HR_BANK_ACCOUNT_ENCRYPTION_KEYS")
HR_BANK_ACCOUNT_ACTIVE_KEY = os.getenv("HR_BANK_ACCOUNT_ACTIVE_KEY", "")
HR_BANK_ACCOUNT_LOOKUP_KEY = os.getenv("HR_BANK_ACCOUNT_LOOKUP_KEY", "")
# Payroll employee identity documents (ID card) use a dedicated purpose key.
# Missing keys fail closed on encrypted ID writes and plaintext reveals.
PAYROLL_IDENTITY_ENCRYPTION_KEYS = env_object("PAYROLL_IDENTITY_ENCRYPTION_KEYS")
PAYROLL_IDENTITY_ACTIVE_KEY = os.getenv("PAYROLL_IDENTITY_ACTIVE_KEY", "")
PAYROLL_IDENTITY_LOOKUP_KEY = os.getenv("PAYROLL_IDENTITY_LOOKUP_KEY", "")
# 运营核准后配置；未显式声明 periods 时启用自助导入模式，按全局扣款月偏移校验费款所属月。
PAYROLL_STATUTORY_IMPORT_CONFIG = env_object("PAYROLL_STATUTORY_IMPORT_CONFIG")
# 2026-12-17 锁定：M 月薪资默认扣除 M 月五险一金与个税（0 = 同月 M，1 = M+1）。
PAYROLL_DEDUCTION_MONTH_OFFSET = env_int("PAYROLL_DEDUCTION_MONTH_OFFSET", 0)
if PAYROLL_DEDUCTION_MONTH_OFFSET not in (0, 1):
    raise ImproperlyConfigured("PAYROLL_DEDUCTION_MONTH_OFFSET_invalid")
# 以归属月、官方日历摘要和核准文号绑定法定计薪日清单，不将整段连休当成计薪日。
PAYROLL_STATUTORY_PAID_CALENDAR = env_object("PAYROLL_STATUTORY_PAID_CALENDAR")
PAYROLL_MONTHLY_SOURCE_RELEASES = env_object("PAYROLL_MONTHLY_SOURCE_RELEASES")
PAYROLL_CLOSE_CONFIG = env_object("PAYROLL_CLOSE_CONFIG")
PAYROLL_CLOSE_ENCRYPTION_KEYS = env_object("PAYROLL_CLOSE_ENCRYPTION_KEYS")
PAYROLL_CLOSE_ACTIVE_KEY = os.getenv("PAYROLL_CLOSE_ACTIVE_KEY", "")
PAYROLL_FINAL_EXPORT_CONFIG = env_object("PAYROLL_FINAL_EXPORT_CONFIG")
PAYROLL_PAYSLIP_FONT_PATH = os.getenv("PAYROLL_PAYSLIP_FONT_PATH", "")
PAYROLL_BENEFIT_COVERAGE_CONFIG = env_object("PAYROLL_BENEFIT_COVERAGE_CONFIG")
# 2.17.1 §5.1.4 默认附带展示三项用工支出预估（支持环境变量显式覆写）。
PAYROLL_FORECAST_CONFIG = (
    env_object("PAYROLL_FORECAST_CONFIG")
    if "PAYROLL_FORECAST_CONFIG" in os.environ
    else {
        "employer_social": True,
        "employer_fund": True,
        "income_tax": True,
        "employer_liability": True,
    }
)
PAYROLL_FUNDING_NOTICE_ATTEMPTS = max(
    1, min(8, int(os.getenv("PAYROLL_FUNDING_NOTICE_ATTEMPTS", "3")))
)
PAYROLL_FUNDING_RETRY_SECONDS = max(
    1, min(3600, int(os.getenv("PAYROLL_FUNDING_RETRY_SECONDS", "60")))
)
PAYROLL_FUNDING_RECOVERY_SECONDS = max(
    60, min(86400, int(os.getenv("PAYROLL_FUNDING_RECOVERY_SECONDS", "900")))
)
DEBUG = env_bool("DJANGO_DEBUG")
HR_ONBOARDING_ENABLED = env_bool("HR_ONBOARDING_ENABLED", True)
HR_ONBOARDING_BUSINESS_OWNER_USER_ID = env_optional_positive_int(
    "HR_ONBOARDING_BUSINESS_OWNER_USER_ID"
)
WORK_EXPERIENCE_ENABLED = env_bool("WORK_EXPERIENCE_ENABLED")
WORK_EXPERIENCE_BASE_URL = os.getenv("WORK_EXPERIENCE_BASE_URL", "https://newapi.muchenai.com/v1")
WORK_EXPERIENCE_API_KEY = os.getenv("WORK_EXPERIENCE_API_KEY", "")
WORK_EXPERIENCE_MODEL = os.getenv("WORK_EXPERIENCE_MODEL", "gemini-4-hydrogen")
WORK_EXPERIENCE_TIMEOUT = max(1, min(120, int(os.getenv("WORK_EXPERIENCE_TIMEOUT", "45"))))
WORK_EXPERIENCE_OCR_URL = os.getenv("WORK_EXPERIENCE_OCR_URL", "")
WORK_EXPERIENCE_OCR_API_KEY = os.getenv("WORK_EXPERIENCE_OCR_API_KEY", "")
WORK_EXPERIENCE_OCR_TIMEOUT = max(1, min(180, int(os.getenv("WORK_EXPERIENCE_OCR_TIMEOUT", "90"))))
WORK_EXPERIENCE_MAX_RETRIES = max(0, min(8, int(os.getenv("WORK_EXPERIENCE_MAX_RETRIES", "3"))))
WORK_EXPERIENCE_RETRY_SECONDS = max(
    1, min(3600, int(os.getenv("WORK_EXPERIENCE_RETRY_SECONDS", "60")))
)
HR_CONTRACT_RENEWALS_ENABLED = env_bool("HR_CONTRACT_RENEWALS_ENABLED")
HR_ONBOARDING_SIMULATION_ENABLED = False
MMOS_ENVIRONMENT = os.getenv("MMOS_ENVIRONMENT", "development")
ATTENDANCE_TEST_CLOCK_ENABLED = env_bool("ATTENDANCE_TEST_CLOCK_ENABLED")
ATTENDANCE_TEST_CLOCK_ISOLATED_RESOURCES = env_bool("ATTENDANCE_TEST_CLOCK_ISOLATED_RESOURCES")
ATTENDANCE_TEST_CLOCK_FORBIDDEN = False
# Explicitly bind controlled business time to one database; disabled by default.
ATTENDANCE_BUSINESS_CLOCK_ENABLED = env_bool("ATTENDANCE_BUSINESS_CLOCK_ENABLED")
ATTENDANCE_BUSINESS_CLOCK_DATABASE = os.getenv("ATTENDANCE_BUSINESS_CLOCK_DATABASE", "").strip()
# Compatibility reads remain guarded by completeness checks; explicitly disable for emergencies.
FEISHU_CALCULATED_SHEET_READ_ENABLED = env_bool("FEISHU_CALCULATED_SHEET_READ_ENABLED", True)
FEISHU_TABLE_READ_TIMEOUT_SECONDS = max(
    5.0,
    min(120.0, float((os.getenv("FEISHU_TABLE_READ_TIMEOUT_SECONDS") or "").strip() or "30")),
)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "modules.iam.apps.IamConfig",
    "modules.organization.apps.OrganizationConfig",
    "modules.hr.apps.HrConfig",
    "modules.annotation.apps.AnnotationConfig",
    "modules.payroll.apps.PayrollConfig",
    "modules.approval.apps.ApprovalConfig",
    "modules.integration.apps.IntegrationConfig",
    "modules.audit.apps.AuditConfig",
    "modules.assistant.apps.AssistantConfig",
]

MIDDLEWARE = [
    "erp_server.middleware.RequestIdMiddleware",
    "erp_server.middleware.NullByteRejectionMiddleware",
    "erp_server.query_observation.QueryObservationMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "erp_server.middleware.AdminSessionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "erp_server.middleware.ReadRequestScopeMiddleware",
]

# Opt-in only; sampling happens before execution and the threshold after execution.
QUERY_OBSERVATION_ENABLED = env_bool("QUERY_OBSERVATION_ENABLED")
QUERY_OBSERVATION_SAMPLE_RATE = os.getenv("QUERY_OBSERVATION_SAMPLE_RATE", "0.01")
QUERY_OBSERVATION_SLOW_MS = os.getenv("QUERY_OBSERVATION_SLOW_MS", "500")

ROOT_URLCONF = "erp_server.urls"
WSGI_APPLICATION = "erp_server.wsgi.application"
ASGI_APPLICATION = "erp_server.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "enterprise_erp"),
        "USER": os.getenv("POSTGRES_USER", "enterprise_erp"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", "change-me"),
        "HOST": os.getenv("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {"connect_timeout": int(os.getenv("POSTGRES_CONNECT_TIMEOUT", "3"))},
    }
}

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
    }
}

AUTH_USER_MODEL = "iam.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_NAME = "erp_sessionid"
SESSION_COOKIE_AGE = env_int("DJANGO_SESSION_COOKIE_AGE", 24 * 60 * 60)
SESSION_ABSOLUTE_MAX_AGE = env_int("DJANGO_SESSION_ABSOLUTE_MAX_AGE", 7 * 24 * 60 * 60)
SESSION_RENEW_INTERVAL = env_int("DJANGO_SESSION_RENEW_INTERVAL", 15 * 60)
CSRF_COOKIE_NAME = "erp_csrftoken"
SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE")
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_COOKIE_SAMESITE = "Lax"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
LEGACY_MEDIA_ROOT = os.getenv("LEGACY_MEDIA_ROOT", "")

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

TOS_ENDPOINT = os.getenv("TOS_ENDPOINT", "")
TOS_REGION = os.getenv("TOS_REGION", "")
TOS_BUCKET_NAME = os.getenv("TOS_BUCKET_NAME", "")
TOS_ACCESS_KEY = os.getenv("TOS_ACCESS_KEY", "")
TOS_SECRET_KEY = os.getenv("TOS_SECRET_KEY", "")
TOS_SECURITY_TOKEN = os.getenv("TOS_SECURITY_TOKEN", "")
TOS_KEY_PREFIX = os.getenv("TOS_KEY_PREFIX", "enterprise-erp")
TOS_CUSTOM_DOMAIN = os.getenv("TOS_CUSTOM_DOMAIN", "")
TOS_SIGNED_URL_EXPIRE_SECONDS = int(os.getenv("TOS_SIGNED_URL_EXPIRE_SECONDS", "3600"))
TOS_ENABLED = env_bool("TOS_ENABLED", bool(TOS_BUCKET_NAME))
TOS_CONFIG_FILE = os.getenv("TOS_CONFIG_FILE", "")
TOS_CONFIG_VERSION = ""
if TOS_CONFIG_FILE:
    _tos_config = load_tos_config(TOS_CONFIG_FILE)
    TOS_CONFIG_VERSION = _tos_config["version"]
    TOS_ENDPOINT = _tos_config["TOS_ENDPOINT"]
    TOS_REGION = _tos_config["TOS_REGION"]
    TOS_BUCKET_NAME = _tos_config["TOS_BUCKET_NAME"]
    TOS_ACCESS_KEY = _tos_config["TOS_ACCESS_KEY"]
    TOS_SECRET_KEY = _tos_config["TOS_SECRET_KEY"]
    TOS_SECURITY_TOKEN = _tos_config["TOS_SECURITY_TOKEN"]
    TOS_KEY_PREFIX = _tos_config["TOS_KEY_PREFIX"]
    TOS_CUSTOM_DOMAIN = _tos_config["TOS_CUSTOM_DOMAIN"]
    TOS_SIGNED_URL_EXPIRE_SECONDS = _tos_config["TOS_SIGNED_URL_EXPIRE_SECONDS"]
    TOS_ENABLED = _tos_config["TOS_ENABLED"]
    del _tos_config

_tos_required_settings = {
    "TOS_ENDPOINT": TOS_ENDPOINT,
    "TOS_REGION": TOS_REGION,
    "TOS_BUCKET_NAME": TOS_BUCKET_NAME,
    "TOS_ACCESS_KEY": TOS_ACCESS_KEY,
    "TOS_SECRET_KEY": TOS_SECRET_KEY,
}
if TOS_ENABLED:
    _tos_missing_settings = [name for name, value in _tos_required_settings.items() if not value]
    if _tos_missing_settings:
        raise ImproperlyConfigured(
            "TOS configuration is incomplete; missing: " + ", ".join(_tos_missing_settings)
        )
    STORAGES["default"] = {"BACKEND": "modules.integration.storage.TOSStorage"}

CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/1")
CELERY_TASK_DEFAULT_QUEUE = os.getenv("CELERY_TASK_DEFAULT_QUEUE", "celery")
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/2")
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 15 * 60
CELERY_TIMEZONE = "Asia/Shanghai"
CELERY_ENABLE_UTC = True
HOLIDAY_CALENDAR_REFRESH_ENABLED = env_bool("HOLIDAY_CALENDAR_REFRESH_ENABLED", False)
DEFAULT_HOLIDAY_CALENDAR_SOURCE_URLS = [
    "https://fastly.jsdelivr.net/gh/NateScarlet/holiday-cn@master/{year}.json",
    "https://cdn.jsdelivr.net/gh/NateScarlet/holiday-cn@master/{year}.json",
    "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/{year}.json",
]
HOLIDAY_CALENDAR_SOURCE_URLS = (
    env_list("HOLIDAY_CALENDAR_SOURCE_URLS") or DEFAULT_HOLIDAY_CALENDAR_SOURCE_URLS
)
TRIAL_RECOMMENDATION_TTL_SECONDS = int(os.getenv("TRIAL_RECOMMENDATION_TTL_SECONDS", "900"))
TRIAL_RESOURCE_DISPATCH_STALE_SECONDS = int(
    os.getenv("TRIAL_RESOURCE_DISPATCH_STALE_SECONDS", "300")
)
TRIAL_RESOURCE_DISPATCH_SCAN_LIMIT = int(os.getenv("TRIAL_RESOURCE_DISPATCH_SCAN_LIMIT", "100"))
TRIAL_RESOURCE_INBOX_STALE_SECONDS = int(os.getenv("TRIAL_RESOURCE_INBOX_STALE_SECONDS", "300"))
TRIAL_RESOURCE_INBOX_SCAN_LIMIT = int(os.getenv("TRIAL_RESOURCE_INBOX_SCAN_LIMIT", "100"))
CELERY_BEAT_SCHEDULE = {
    "recover-operation-cards": {
        "task": "modules.audit.tasks.recover_operation_cards",
        "schedule": 600,
    },
    "payroll-coverage-daily": {
        "task": "payroll.coverage.daily",
        "schedule": crontab(hour=9, minute=10),
    },
    "payroll-sweep-expired-special-cost-plans": {
        "task": "modules.payroll.tasks.sweep_expired_special_cost_plans",
        "schedule": crontab(hour=0, minute=10),
    },
    "payroll-close-preflight": {
        "task": "modules.payroll.tasks.scan_close_preflight",
        "schedule": crontab(minute=20),
    },
    "payroll-close-notices-recovery": {
        "task": "modules.payroll.tasks.recover_close_notices",
        "schedule": 900.0,
    },
    "payroll-funding-eighth": {
        "task": "modules.payroll.tasks.schedule_funding_notices",
        "schedule": crontab(day_of_month=8, hour=9, minute=0),
    },
    "payroll-funding-notice-recovery": {
        "task": "modules.payroll.tasks.recover_funding_notices",
        "schedule": float(PAYROLL_FUNDING_RECOVERY_SECONDS),
    },
    "cleanup-unpublished-files": {
        "task": "modules.integration.tasks.cleanup_unpublished_files_task",
        "schedule": 60.0,
    },
    "refresh-company-holiday-calendar": {
        "task": "modules.organization.tasks.schedule_holiday_calendar_refresh_task",
        "schedule": crontab(hour=6, minute=10),
    },
    "recover-project-flow-events": {
        "task": "modules.annotation.tasks.recover_project_flow_events_task",
        "schedule": 60.0,
    },
    "output-sync-daily": {
        "task": "modules.annotation.tasks.schedule_output_sync_task",
        "schedule": crontab(hour=0, minute=0),
        "args": ("DAILY",),
    },
    "output-sync-friday": {
        "task": "modules.annotation.tasks.schedule_output_sync_task",
        "schedule": crontab(hour=13, minute=0, day_of_week=5),
        "args": ("FRIDAY",),
    },
    "recover-pm-month-attendance": {
        "task": "modules.annotation.tasks.recover_attendance_month_changes_task",
        "schedule": 60.0,
    },
    "recover-output-sync": {
        "task": "modules.annotation.tasks.recover_output_sync_jobs_task",
        "schedule": 60.0,
    },
    "recover-outing-test-requests": {
        "task": "modules.integration.tasks.queue_due_outing_tests_task",
        "schedule": 60.0,
    },
    "read-approval-display-metadata": {
        "task": "modules.integration.tasks.queue_approval_display_reads_task",
        "schedule": 60.0,
    },
    "recover-approval-events": {
        "task": "modules.integration.tasks.recover_approval_events_task",
        "schedule": 60.0,
    },
    "apply-due-approval-changes": {
        "task": "modules.integration.tasks.process_due_approval_changes_task",
        "schedule": 60.0,
    },
    "recover-directory-imports": {
        "task": "modules.integration.tasks.recover_directory_imports_task",
        "schedule": 60.0,
    },
    "recover-directory-previews": {
        "task": "modules.integration.tasks.recover_directory_previews_task",
        "schedule": 60.0,
    },
    "expire-available-requirements": {
        "task": "modules.annotation.tasks.expire_requirements_task",
        "schedule": 60.0,
    },
    "recover-trial-resource-dispatches": {
        "task": "modules.integration.tasks.recover_trial_resource_dispatches_task",
        "schedule": 60.0,
    },
    "recover-trial-resource-inbox-events": {
        "task": "modules.integration.tasks.recover_trial_resource_inbox_events_task",
        "schedule": 60.0,
    },
}

FEISHU_CLIENT_ID = os.getenv("FEISHU_CLIENT_ID", "")
FEISHU_CLIENT_SECRET = os.getenv("FEISHU_CLIENT_SECRET", "")
# Login remains independent; a missing business credential must never use another bot.
FEISHU_PROJECT_APP_ID = os.getenv("FEISHU_PROJECT_APP_ID", "")
FEISHU_PROJECT_APP_SECRET = os.getenv("FEISHU_PROJECT_APP_SECRET", "")
FEISHU_PROJECT_APP_CONFIG_FILE = os.getenv("FEISHU_PROJECT_APP_CONFIG_FILE", "")
# Independent observer checks this file each sweep; it never uses its credentials.
REMINDER_PROJECT_APP_CONFIG_FILE = os.getenv("REMINDER_PROJECT_APP_CONFIG_FILE", "")
OUTPUT_RUNTIME_MONITORING_ENABLED = env_bool("OUTPUT_RUNTIME_MONITORING_ENABLED", False)
FEISHU_PROJECT_APP_CONFIG_VERSION = ""
if FEISHU_PROJECT_APP_CONFIG_FILE:
    _project_app_config = load_project_app_config(FEISHU_PROJECT_APP_CONFIG_FILE)
    FEISHU_PROJECT_APP_ID = _project_app_config["FEISHU_PROJECT_APP_ID"]
    FEISHU_PROJECT_APP_SECRET = _project_app_config["FEISHU_PROJECT_APP_SECRET"]
    FEISHU_PROJECT_APP_CONFIG_VERSION = _project_app_config["version"]
    del _project_app_config
FEISHU_FINANCE_APP_ID = os.getenv("FEISHU_FINANCE_APP_ID", "")
FEISHU_FINANCE_APP_SECRET = os.getenv("FEISHU_FINANCE_APP_SECRET", "")
# Finance source access is separate from login and HR. No unreviewed workflow defaults.
FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED = env_bool("FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED")
FEISHU_FINANCE_APPROVAL_TENANT_KEY = os.getenv("FEISHU_FINANCE_APPROVAL_TENANT_KEY", "")
FEISHU_FINANCE_APPROVAL_DEFINITIONS = env_object("FEISHU_FINANCE_APPROVAL_DEFINITIONS")
FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = env_object("FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS")
# Optional missed-event reconciliation; no deployment cadence is assumed.
FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE = env_object("FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE")
FEISHU_HR_APP_ID = os.getenv("FEISHU_HR_APP_ID", "")
FEISHU_HR_APP_SECRET = os.getenv("FEISHU_HR_APP_SECRET", "")
FEISHU_RECRUITMENT_BASE_ID = os.getenv("FEISHU_RECRUITMENT_BASE_ID", "")
FEISHU_RECRUITMENT_TABLE_ID = os.getenv("FEISHU_RECRUITMENT_TABLE_ID", "")
FEISHU_APPROVAL_APP_PROFILE = os.getenv("FEISHU_APPROVAL_APP_PROFILE", "legacy")
FEISHU_HR_EVENT_ENCRYPT_KEY = os.getenv("FEISHU_HR_EVENT_ENCRYPT_KEY", "")
FEISHU_HR_EVENT_VERIFICATION_TOKEN = os.getenv("FEISHU_HR_EVENT_VERIFICATION_TOKEN", "")
FEISHU_REDIRECT_URI = os.getenv("FEISHU_REDIRECT_URI", "")
FEISHU_DEV_HTTP_CALLBACK_HOSTS = env_list("FEISHU_DEV_HTTP_CALLBACK_HOSTS")
FEISHU_SSO_ENABLED = env_bool("FEISHU_SSO_ENABLED")
FEISHU_DIRECTORY_IMPORT_ENABLED = env_bool("FEISHU_DIRECTORY_IMPORT_ENABLED")
FEISHU_DIRECTORY_ACCOUNTS_ENABLED = env_bool("FEISHU_DIRECTORY_ACCOUNTS_ENABLED")
FEISHU_PERSON_AUTO_LINK_ENABLED = env_bool("FEISHU_PERSON_AUTO_LINK_ENABLED", True)
FEISHU_PERSON_AUTO_LINK_INTERVAL_SECONDS = max(
    60, int(os.getenv("FEISHU_PERSON_AUTO_LINK_INTERVAL_SECONDS", "300"))
)
FEISHU_PERSON_AUTO_LINK_BATCH_SIZE = max(
    1, min(100, int(os.getenv("FEISHU_PERSON_AUTO_LINK_BATCH_SIZE", "50")))
)
FEISHU_PERSON_AUTO_LINK_RETRY_SECONDS = max(
    300, int(os.getenv("FEISHU_PERSON_AUTO_LINK_RETRY_SECONDS", "3600"))
)
FEISHU_EVENT_ENCRYPT_KEY = os.getenv("FEISHU_EVENT_ENCRYPT_KEY", "")
FEISHU_EVENT_VERIFICATION_TOKEN = os.getenv("FEISHU_EVENT_VERIFICATION_TOKEN", "")
FEISHU_APPROVAL_PROCESSING_ENABLED = env_bool("FEISHU_APPROVAL_PROCESSING_ENABLED")
FEISHU_APPROVAL_EXECUTION_ENABLED = env_bool("FEISHU_APPROVAL_EXECUTION_ENABLED")
FEISHU_APPROVAL_WEBSOCKET_ENABLED = env_bool("FEISHU_APPROVAL_WEBSOCKET_ENABLED")
FEISHU_HR_APPROVAL_OVERRIDES = env_object("FEISHU_HR_APPROVAL_OVERRIDES")
FEISHU_OUTING_TEST = env_object("FEISHU_OUTING_TEST")
FEISHU_OUTING_SUBMIT_ENABLED = env_bool("FEISHU_OUTING_SUBMIT_ENABLED")
FEISHU_ALLOWED_TENANT_KEYS = env_list("FEISHU_ALLOWED_TENANT_KEYS")
FEISHU_OAUTH_SCOPES = env_list("FEISHU_OAUTH_SCOPES", "contact:user.employee_id:readonly")
PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED = env_bool(
    "PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED", True
)

# 回调授权码可能出现在开发服务器 URL 日志里；日志层统一去掉查询参数。
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"safe_request": {"()": "erp_server.logging.SafeRequestLog"}},
    "handlers": {"safe_console": {"class": "logging.StreamHandler", "filters": ["safe_request"]}},
    "loggers": {
        "erp_server.query_observation": {
            "handlers": ["safe_console"],
            "level": "INFO",
            "propagate": False,
        },
        "modules.hr.onboarding": {
            "handlers": ["safe_console"],
            "level": "INFO",
            "propagate": False,
        },
        "django.server": {"handlers": ["safe_console"], "level": "INFO", "propagate": False},
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
        "modules.integration.feishu.approval_websocket": {
            "handlers": ["safe_console"],
            "level": "INFO",
            "propagate": False,
        },
        "modules.integration.feishu.table_client": {
            "handlers": ["safe_console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}

# Must be explicitly enabled only after separate real-group authorization.
FEISHU_PROJECT_GROUPS_ENABLED = env_bool("FEISHU_PROJECT_GROUPS_ENABLED")
CELERY_BEAT_SCHEDULE["recover-project-groups"] = {
    "task": "modules.integration.tasks.recover_project_groups_task",
    "schedule": 60.0,
}

# Persisted on new applications/requirements; existing records retain their revision.
PROJECT_FLOW_REVISION = 7
PROJECT_UNIFIED_INITIATION_ENABLED = env_bool("PROJECT_UNIFIED_INITIATION_ENABLED", True)


CELERY_BEAT_SCHEDULE.update(
    {
        "operating-friday-reminders": {
            "task": "modules.annotation.tasks.schedule_operating_weekly_reminders_task",
            "schedule": crontab(hour=10, minute=0, day_of_week=5),
        },
        "project-monthly-maintenance": {
            "task": "modules.annotation.tasks.schedule_project_monthly_maintenance_task",
            "schedule": crontab(hour=10, minute=0, day_of_week=5, day_of_month="8-14"),
        },
        "project-output-inactivity": {
            "task": "modules.annotation.tasks.schedule_project_inactivity_reminders_task",
            "schedule": crontab(hour=10, minute=0),
        },
        "recover-project-maintenance-events": {
            "task": "modules.annotation.tasks.recover_project_maintenance_events_task",
            "schedule": 60.0,
        },
    }
)

CELERY_BEAT_SCHEDULE["recover-operating-calculations"] = {
    "task": "modules.annotation.tasks.recover_operating_calculations_task",
    "schedule": 60.0,
}

# Recover only durable, explicitly authorized finance read jobs; no source scan or payment action.
CELERY_BEAT_SCHEDULE["recover-finance-approval-reads"] = {
    "task": "modules.integration.tasks.recover_finance_approval_reads_task",
    "schedule": 60.0,
}

CELERY_BEAT_SCHEDULE["schedule-contract-syncs"] = {
    "task": "modules.integration.tasks.schedule_contract_syncs_task",
    "schedule": 60.0,
}
CELERY_BEAT_SCHEDULE["recover-contract-syncs"] = {
    "task": "modules.integration.tasks.recover_contract_syncs_task",
    "schedule": 60.0,
}
CELERY_BEAT_SCHEDULE["recover-personnel-attachments"] = {
    "task": "modules.integration.tasks.recover_personnel_attachments_task",
    "schedule": 60.0,
}
CELERY_BEAT_SCHEDULE["recover-contract-attachments"] = {
    "task": "modules.integration.tasks.recover_contract_attachments_task",
    "schedule": 60.0,
}

# Enable only after reviewed project-bot APPROVED sample and controlled-download validation.
PROJECT_INCENTIVE_APPROVAL_CODE = (
    os.getenv("PROJECT_INCENTIVE_APPROVAL_CODE", "3F3054C4-7F77-4C43-BA19-7D9C83726514").strip()
    or "3F3054C4-7F77-4C43-BA19-7D9C83726514"
)
# 闭环二专项补贴（AK）唯一来源：飞书「专项补贴/奖金申请通道」审批码（支持逗号分隔多审批码）。
FEISHU_SPECIAL_SUBSIDY_APPROVAL_CODES = [
    code.strip()
    for code in os.getenv(
        "FEISHU_SPECIAL_SUBSIDY_APPROVAL_CODES",
        "21CE312F-EE90-4F32-9304-477E56D121E8",
    ).split(",")
    if code.strip()
]
PROJECT_INCENTIVE_SYNC_ENABLED = (
    os.getenv("PROJECT_INCENTIVE_SYNC_ENABLED", "false").lower() == "true"
)
PROJECT_INCENTIVE_LIVE_VERIFIED = (
    os.getenv("PROJECT_INCENTIVE_LIVE_VERIFIED", "false").lower() == "true"
)
PROJECT_INCENTIVE_ATTACHMENT_HOSTS = [
    host.strip()
    for host in os.getenv(
        "PROJECT_INCENTIVE_ATTACHMENT_HOSTS", "internal-api-drive-stream.feishu.cn"
    ).split(",")
    if host.strip()
]
# Operational resource bounds, not business attachment policy. Fail visibly when exceeded.
PROJECT_INCENTIVE_MAX_ATTACHMENT_BYTES = int(
    os.getenv("PROJECT_INCENTIVE_MAX_ATTACHMENT_BYTES", "104857600")
)
PROJECT_INCENTIVE_MAX_FILES_PER_GROUP = int(
    os.getenv("PROJECT_INCENTIVE_MAX_FILES_PER_GROUP", "100")
)
PROJECT_INCENTIVE_ATTACHMENT_READ_SECONDS = int(
    os.getenv("PROJECT_INCENTIVE_ATTACHMENT_READ_SECONDS", "60")
)
CELERY_BEAT_SCHEDULE["recover-project-incentive-approvals"] = {
    "task": "modules.integration.tasks.recover_project_incentive_jobs_task",
    "schedule": 600.0,
}

MMOS_CLI_INSTANCE_ID = os.getenv("MMOS_CLI_INSTANCE_ID", "")

MMOS_CLI_TRUSTED_PROXY_CIDRS = [
    value.strip()
    for value in os.getenv("MMOS_CLI_TRUSTED_PROXY_CIDRS", "").split(",")
    if value.strip()
]


CELERY_BEAT_SCHEDULE["discover-cli-file-cleanup"] = {
    "task": "modules.integration.tasks.discover_cli_file_cleanup_candidates",
    "schedule": 600.0,
}
CELERY_BEAT_SCHEDULE["recover-cli-file-cleanup"] = {
    "task": "modules.integration.tasks.recover_cli_file_cleanup",
    "schedule": 600.0,
}

RECRUITMENT_MANAGER_POSITION_ID = int(os.getenv("RECRUITMENT_MANAGER_POSITION_ID", "0"))
RECRUITMENT_HR_DEPARTMENT_ID = int(os.getenv("RECRUITMENT_HR_DEPARTMENT_ID", "0"))
RECRUITMENT_CONDITIONAL_DEPARTMENT_IDS = json.loads(
    os.getenv("RECRUITMENT_CONDITIONAL_DEPARTMENT_IDS", "{}")
)
# Explicit source-document catalog until a shared company workplace catalog is available.
RECRUITMENT_WORK_LOCATIONS = [
    {"id": index, "name": name}
    for index, name in enumerate(
        (
            "渝-渝中挑花厂",
            "川-成都太平洋",
            "渝-南岸千方产业园",
            "川-德阳",
            "线上",
            "渝-汉国中心",
            "渝-金山中心",
            "驻场",
        ),
        start=1,
    )
]
FEISHU_RECRUITMENT_WRITE_ENABLED = (
    os.getenv("FEISHU_RECRUITMENT_WRITE_ENABLED", "false").lower() == "true"
)
FEISHU_RECRUITMENT_TENANT_KEY = os.getenv("FEISHU_RECRUITMENT_TENANT_KEY", "")
FEISHU_PROJECT_MASTER_WRITE_ENABLED = (
    os.getenv("FEISHU_PROJECT_MASTER_WRITE_ENABLED", "false").lower() == "true"
)
FEISHU_PROJECT_MASTER_BASE_ID = os.getenv(
    "FEISHU_PROJECT_MASTER_BASE_ID", "UvQjbxGtSaTvf9sNUppcunlEnyg"
)
FEISHU_PROJECT_MASTER_TABLE_ID = os.getenv("FEISHU_PROJECT_MASTER_TABLE_ID", "tbl4JSVcE1olorFI")
CELERY_BEAT_SCHEDULE["recruitment-maintenance"] = {
    "task": "modules.hr.tasks.maintain_recruitment_requests_task",
    "schedule": 60.0,
}
CELERY_BEAT_SCHEDULE["recover-project-feishu-master-syncs"] = {
    "task": "modules.annotation.tasks.recover_project_feishu_master_syncs_task",
    "schedule": 300.0,
}


# An approved company provider maps verified onboarding evidence and FASC results.
# Keep the provider factory empty until the private UAT/production configuration and
# template/actor mapping have passed the integration preflight.
CONTRACT_SIGNING_MODE = os.getenv("CONTRACT_SIGNING_MODE", "hybrid").strip().lower() or "hybrid"
if CONTRACT_SIGNING_MODE not in {"hybrid", "legacy_template", "word_pdf"}:
    raise ValueError("CONTRACT_SIGNING_MODE must be one of: hybrid, legacy_template, word_pdf")
FEISHU_CONTRACT_ALERT_CHAT_ID = os.getenv("FEISHU_CONTRACT_ALERT_CHAT_ID", "")

CELERY_TASK_ROUTES = {
    "modules.hr.tasks.process_contract_dispatch_item_task": {
        "queue": "contract_signing",
    },
    "modules.integration.tasks.backfill_recent_approval_execution_instances_task": {
        "queue": "hr-approval-execution",
    },
}

FADADA_ONBOARDING_PROVIDER_FACTORY = os.getenv("FADADA_ONBOARDING_PROVIDER_FACTORY", "")
FADADA_SERVICE_URL = os.getenv("FADADA_SERVICE_URL", "https://uat-api.fadada.com/api/v5").rstrip(
    "/"
)
FADADA_APP_ID = os.getenv("FADADA_APP_ID", "")
FADADA_APP_SECRET = os.getenv("FADADA_APP_SECRET", "")
FADADA_OPEN_CORP_ID = os.getenv("FADADA_OPEN_CORP_ID", "")
FADADA_OWNER_OPEN_ID = os.getenv("FADADA_OWNER_OPEN_ID", "")
FADADA_SIGN_TEMPLATE_ID = os.getenv("FADADA_SIGN_TEMPLATE_ID", "")
FADADA_ONBOARDING_TEMPLATE_PAYLOAD = env_object("FADADA_ONBOARDING_TEMPLATE_PAYLOAD")
FADADA_ONBOARDING_TEMPLATE_PAYLOADS = env_object("FADADA_ONBOARDING_TEMPLATE_PAYLOADS")
FADADA_RENEWAL_TEMPLATE_PAYLOADS = env_object("FADADA_RENEWAL_TEMPLATE_PAYLOADS")
FADADA_RENEWAL_COMPANY_ID = os.getenv("FADADA_RENEWAL_COMPANY_ID", "")
HR_RENEWAL_ISSUANCE_ENABLED = env_bool("HR_RENEWAL_ISSUANCE_ENABLED")
FEISHU_RENEWAL_NOTIFICATIONS_ENABLED = env_bool("FEISHU_RENEWAL_NOTIFICATIONS_ENABLED")
HR_RENEWAL_SALARY_UNIT = os.getenv("HR_RENEWAL_SALARY_UNIT", "")
HR_POSITION_SOURCE_OPTIONS = env_object("HR_POSITION_SOURCE_OPTIONS")
MMOS_PUBLIC_BASE_URL = os.getenv("MMOS_PUBLIC_BASE_URL", "")
FADADA_RESULT_CONTRACT_NUMBER_PATH = os.getenv("FADADA_RESULT_CONTRACT_NUMBER_PATH", "")
FADADA_RESULT_SIGNING_COMPANY_PATH = os.getenv("FADADA_RESULT_SIGNING_COMPANY_PATH", "")
FADADA_REQUEST_TIMEOUT_SECONDS = float(os.getenv("FADADA_REQUEST_TIMEOUT_SECONDS", "15"))
FADADA_DOWNLOAD_MAX_BYTES = int(os.getenv("FADADA_DOWNLOAD_MAX_BYTES", str(50 * 1024 * 1024)))
# Optional shared secret checked on the callback endpoint. The callback only re-reads
# the vendor status, so an unauthenticated request cannot forge a signed contract; the
# token still keeps unknown senders from driving vendor calls.
FADADA_CALLBACK_TOKEN = os.getenv("FADADA_CALLBACK_TOKEN", "")
if FADADA_ONBOARDING_PROVIDER_FACTORY or CONTRACT_SIGNING_MODE in {"hybrid", "word_pdf"}:
    CELERY_BEAT_SCHEDULE["follow-up-onboarding-contracts"] = {
        "task": "modules.hr.tasks.queue_direct_contract_followups_task",
        "schedule": 300.0,
    }


if HR_ONBOARDING_ENABLED:
    CELERY_BEAT_SCHEDULE["recover-formal-onboarding-registrations"] = {
        "task": "modules.hr.tasks.recover_formal_onboarding_registrations_task",
        "schedule": 60.0,
    }
    CELERY_BEAT_SCHEDULE["refresh-onboarding-anomalies"] = {
        "task": "modules.hr.tasks.refresh_onboarding_anomalies_task",
        "schedule": crontab(hour=10, minute=0),
    }

if HR_CONTRACT_RENEWALS_ENABLED:
    CELERY_BEAT_SCHEDULE["maintain-renewal-execution"] = {
        "task": "modules.hr.tasks.maintain_renewal_execution_task",
        "schedule": 60.0,
    }
    CELERY_BEAT_SCHEDULE["scan-contract-renewals"] = {
        "task": "modules.hr.tasks.scan_contract_renewals_task",
        "schedule": crontab(minute="*/10"),
    }
    CELERY_BEAT_SCHEDULE["sync-contract-renewal-pm-tasks"] = {
        "task": "modules.hr.tasks.sync_contract_renewal_pm_tasks_task",
        "schedule": crontab(minute="*/10"),
    }
    CELERY_BEAT_SCHEDULE["refresh-contract-renewal-reminders"] = {
        "task": "modules.hr.tasks.refresh_contract_renewal_reminders_task",
        "schedule": crontab(hour=10, minute=0),
    }


FEISHU_ONBOARDING_ACTIVATION_ENABLED = env_bool("FEISHU_ONBOARDING_ACTIVATION_ENABLED")
FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED = env_bool("FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED")
if FEISHU_ONBOARDING_ACTIVATION_ENABLED:
    CELERY_BEAT_SCHEDULE["recover-onboarding-account-requests"] = {
        "task": "modules.hr.tasks.recover_onboarding_account_requests_task",
        "schedule": 60.0,
    }
if FEISHU_ONBOARDING_ACTIVATION_ENABLED:
    CELERY_BEAT_SCHEDULE["verify-onboarding-feishu-activation"] = {
        "task": "modules.hr.tasks.poll_onboarding_feishu_activation_task",
        "schedule": 300.0,
    }


FEISHU_CANDIDATE_SYNC_ENABLED = env_bool("FEISHU_CANDIDATE_SYNC_ENABLED")
FEISHU_TRAINING_CHECKOUT_REDIRECT_URI = os.getenv("FEISHU_TRAINING_CHECKOUT_REDIRECT_URI", "")
FEISHU_TRAINING_WRITE_ENABLED = env_bool("FEISHU_TRAINING_WRITE_ENABLED")
FEISHU_TRAINING_NOTIFICATIONS_ENABLED = env_bool("FEISHU_TRAINING_NOTIFICATIONS_ENABLED")
FEISHU_TRAINING_RECRUITMENT_CHAT_ID = os.getenv("FEISHU_TRAINING_RECRUITMENT_CHAT_ID", "")
CELERY_BEAT_SCHEDULE["recover-attendance-approval-reads"] = {
    "task": "modules.integration.tasks.recover_attendance_approval_reads_task",
    "schedule": 60.0,
}
if HR_ONBOARDING_ENABLED:
    CELERY_BEAT_SCHEDULE["maintain-project-training"] = {
        "task": "modules.hr.tasks.maintain_project_training_task",
        "schedule": 60.0,
    }
FEISHU_CANDIDATE_SYNC_SOURCE = (
    env_object("FEISHU_CANDIDATE_SYNC_SOURCE") if os.getenv("FEISHU_CANDIDATE_SYNC_SOURCE") else {}
)
FEISHU_PERSONNEL_SOURCE = (
    env_object("FEISHU_PERSONNEL_SOURCE") if os.getenv("FEISHU_PERSONNEL_SOURCE") else {}
)
FEISHU_PERSONNEL_SOURCE_SYNC_SECONDS = max(
    300,
    int(os.getenv("FEISHU_PERSONNEL_SOURCE_SYNC_SECONDS", "3600")),
)
if FEISHU_PERSONNEL_SOURCE.get("fields"):
    CELERY_BEAT_SCHEDULE["sync-personnel-sources"] = {
        "task": "modules.integration.tasks.sync_personnel_sources_task",
        "schedule": float(FEISHU_PERSONNEL_SOURCE_SYNC_SECONDS),
    }
FEISHU_PERSONAL_ATTENDANCE = (
    env_object("FEISHU_PERSONAL_ATTENDANCE") if os.getenv("FEISHU_PERSONAL_ATTENDANCE") else {}
)
if FEISHU_PERSONAL_ATTENDANCE.get("enabled") is True:
    CELERY_BEAT_SCHEDULE["read-previous-month-personal-attendance"] = {
        "task": "modules.integration.tasks.schedule_monthly_personal_attendance_task",
        "schedule": crontab(day_of_month=3, hour=3, minute=0),
    }
    CELERY_BEAT_SCHEDULE["recover-monthly-personal-attendance"] = {
        "task": "modules.integration.tasks.recover_monthly_personal_attendance_task",
        "schedule": 60.0,
    }
    CELERY_BEAT_SCHEDULE["refresh-current-month-personal-attendance"] = {
        "task": "modules.integration.tasks.schedule_daily_personal_attendance_task",
        "schedule": crontab(hour=0, minute=5),
    }
    CELERY_BEAT_SCHEDULE["recover-daily-personal-attendance"] = {
        "task": "modules.integration.tasks.recover_daily_personal_attendance_task",
        "schedule": 60.0,
    }
if HR_ONBOARDING_ENABLED and FEISHU_CANDIDATE_SYNC_ENABLED:
    CELERY_BEAT_SCHEDULE["schedule-candidate-syncs"] = {
        "task": "modules.integration.tasks.schedule_candidate_syncs_task",
        "schedule": crontab(hour=0, minute=0),
    }
    CELERY_BEAT_SCHEDULE["recover-candidate-syncs"] = {
        "task": "modules.integration.tasks.recover_candidate_syncs_task",
        "schedule": 60.0,
    }

FEISHU_ONBOARDING_CANDIDATE_SOURCE = (
    env_object("FEISHU_ONBOARDING_CANDIDATE_SOURCE")
    if os.getenv("FEISHU_ONBOARDING_CANDIDATE_SOURCE")
    else {}
)
FEISHU_ONBOARDING_SIGNING_SOURCE = (
    env_object("FEISHU_ONBOARDING_SIGNING_SOURCE")
    if os.getenv("FEISHU_ONBOARDING_SIGNING_SOURCE")
    else {}
)
if HR_ONBOARDING_ENABLED and FEISHU_ONBOARDING_SIGNING_SOURCE:
    CELERY_BEAT_SCHEDULE["sync-onboarding-signatures"] = {
        "task": "modules.integration.tasks.sync_onboarding_signatures_task",
        "schedule": 300.0,
    }

FEISHU_ONBOARDING_OFFER_SOURCE = (
    env_object("FEISHU_ONBOARDING_OFFER_SOURCE")
    if os.getenv("FEISHU_ONBOARDING_OFFER_SOURCE")
    else {}
)
FEISHU_OFFER_COMPENSATION_SOURCE = (
    env_object("FEISHU_OFFER_COMPENSATION_SOURCE")
    if os.getenv("FEISHU_OFFER_COMPENSATION_SOURCE")
    else {}
)
ONBOARDING_MATERIALS_ENABLED = env_bool("ONBOARDING_MATERIALS_ENABLED") or bool(
    FEISHU_ONBOARDING_OFFER_SOURCE
)
if FEISHU_ONBOARDING_OFFER_SOURCE:
    CELERY_BEAT_SCHEDULE["sync-onboarding-offer-sources"] = {
        "task": "modules.integration.tasks.sync_onboarding_offer_sources_task",
        "schedule": 1800.0,
    }

if WORK_EXPERIENCE_ENABLED:
    CELERY_BEAT_SCHEDULE["recover-work-experience"] = {
        "task": "modules.hr.tasks.recover_work_experience_task",
        "schedule": min(60.0, float(WORK_EXPERIENCE_RETRY_SECONDS)),
    }

CELERY_BEAT_SCHEDULE["recover-personnel-schedules"] = {
    "task": "modules.annotation.tasks.recover_personnel_schedules_task",
    "schedule": 60.0,
}

CELERY_BEAT_SCHEDULE["scan-auto-person-links"] = {
    "task": "modules.integration.tasks.scan_auto_person_links_task",
    "schedule": float(FEISHU_PERSON_AUTO_LINK_INTERVAL_SECONDS),
}
CELERY_BEAT_SCHEDULE["backfill-recent-hr-approval-executions"] = {
    "task": "modules.integration.tasks.backfill_recent_approval_execution_instances_task",
    "schedule": 7200.0,
    "options": {"queue": "hr-approval-execution"},
}
