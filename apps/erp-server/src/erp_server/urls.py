from django.contrib import admin
from django.urls import path

from erp_server.api import api
from erp_server.health import live, ready

urlpatterns = [
    path("health/live", live, name="health-live"),
    path("health/ready", ready, name="health-ready"),
    path("admin/", admin.site.urls),
    path("api/v1/", api.urls),
]
