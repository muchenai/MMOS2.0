from django.contrib import admin
from django.http import JsonResponse
from django.urls import path, re_path

from erp_server.api import api
from erp_server.health import live, ready
from modules.hr.material_intake_views import material_intake, submitted_material_attachment
from modules.iam.admin_login import admin_login


def api_not_found(request, unused=""):
    return JsonResponse({"detail": "Not Found"}, status=404)


urlpatterns = [
    path("health/live", live, name="health-live"),
    path("health/ready", ready, name="health-ready"),
    path("admin/login/", admin_login, name="erp-admin-login"),
    path("admin/", admin.site.urls),
    path("api/v1/public/onboarding-materials/", material_intake, name="onboarding-material-intake"),
    path(
        "api/v1/hr/onboarding-materials/<int:intake_id>/attachments/<str:field>/",
        submitted_material_attachment,
        name="onboarding-material-attachment",
    ),
    path("api/v1/", api.urls),
    re_path(r"^api/.*$", api_not_found, name="api-not-found"),
]
