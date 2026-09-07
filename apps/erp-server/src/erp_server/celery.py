import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "erp_server.settings.production")

app = Celery("enterprise_erp")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
