import os

from celery import Celery
from celery.signals import worker_ready

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "erp_server.settings.production")

app = Celery("enterprise_erp")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


def announce_project_worker_ready(sender=None, **kwargs):
    """Only supervised workers acknowledge their unique startup generation."""
    import subprocess
    from pathlib import Path

    from django.conf import settings
    from django.core.cache import cache

    from modules.integration.storage_profiles import storage_profile_manifest

    nonce = os.getenv("PROJECT_JOBS_RUN_NONCE", "")
    if not nonce or sender is None:
        return
    revision_file = Path(settings.BASE_DIR) / "REVISION"
    if revision_file.is_file():
        revision = revision_file.read_text(encoding="utf-8").strip()
    else:
        try:
            revision = subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=settings.BASE_DIR,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            ).strip()
            dirty = subprocess.check_output(
                ["git", "status", "--porcelain", "--untracked-files=no"],
                cwd=settings.BASE_DIR,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            ).strip()
            if dirty:
                revision += "-dirty"
        except (OSError, subprocess.SubprocessError):
            revision = "unknown"
    cache.set(
        f"project-jobs:ready:{nonce}",
        {
            "nonce": nonce,
            "node": sender.hostname,
            "revision": revision,
            "config_version": settings.FEISHU_PROJECT_APP_CONFIG_VERSION,
            **storage_profile_manifest(),
        },
        timeout=120,
    )


worker_ready.connect(announce_project_worker_ready, weak=False)
