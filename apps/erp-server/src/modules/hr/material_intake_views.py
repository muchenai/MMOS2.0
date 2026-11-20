"""Applicant entry. Fragment credentials are exchanged by CSRF-protected POST."""

import re

from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_http_methods

from modules.iam import services as iam
from modules.iam.services import current_actor

from . import services
from .material_intake_form import MaterialIntakeForm
from .models import Person
from .use_cases.onboarding_material_intake import MaterialIntakeUnavailable

SESSION_KEY = "hr_material_intake"


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def material_intake(request):
    if request.method == "POST" and request.POST.get("intent") == "exchange":
        intake_id = services.exchange_material_link(request.POST.get("token", ""))
        if intake_id is None:
            request.session.pop(SESSION_KEY, None)
            return _page(request, error="填写链接无效或已过期，请联系人事。", status=403)
        request.session.cycle_key()
        request.session[SESSION_KEY] = intake_id
        return redirect("onboarding-material-intake")

    intake_id = request.session.get(SESSION_KEY)
    intake = services.material_intake_for_session(intake_id) if intake_id else None
    if intake is None:
        return _page(request, error="请通过人事发放的填写链接进入。")
    if intake.submitted_at:
        return _page(request, submitted=True)
    form = MaterialIntakeForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
    )
    if request.method == "POST":
        if request.POST.get("intake_id") != str(intake.pk):
            return _page(request, error="填写会话已变化，请从原链接重新进入。", status=409)
        if form.is_valid():
            fields = dict(form.cleaned_data)
            files = {
                key: fields.pop(key) for key in ("identity_file", "education_file", "bank_file")
            }
            for key in ("entered_on", "leaves_on"):
                if fields[key]:
                    fields[key] = fields[key].isoformat()
            try:
                services.submit_material_intake(intake.pk, fields, files)
            except MaterialIntakeUnavailable:
                return _page(request, error="招聘来源已变化，请联系人事核对。", status=409)
            except OSError:
                return _page(
                    request,
                    intake=intake,
                    form=form,
                    error="附件暂未保存，请重试。",
                    status=503,
                )
            return redirect("onboarding-material-intake")
    return _page(request, intake=intake, form=form, status=422 if request.method == "POST" else 200)


def _page(request, *, status=200, **context):
    if request.headers.get("Accept") == "application/json":
        form = context.get("form")
        return JsonResponse(
            {
                "submitted": bool(context.get("submitted")),
                "error": context.get("error", ""),
                "fields": form.errors.get_json_data() if form is not None and form.is_bound else {},
            },
            status=status,
        )
    response = render(request, "hr/material_intake.html", context, status=status)
    response["Referrer-Policy"] = "no-referrer"
    response["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'self'; script-src 'self'; "
        "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    )
    return response


@never_cache
@require_GET
@sensitive_variables()
def submitted_material_attachment(request, intake_id, field):
    actor = current_actor(request)
    if actor is None:
        return HttpResponse(status=401)
    intake = services.read_submitted_material(actor, intake_id)
    if intake is None or field not in {"identity_file", "education_file", "bank_file"}:
        raise Http404
    if field == "bank_file":
        raise Http404
    try:
        scope = iam.business_object_scope(actor, "hr.view_person_material_attachments")
    except PermissionDenied:
        return HttpResponse(status=403)
    person_id = intake.receipt.bound_person_id if intake.receipt else None
    if not person_id or not Person.objects.filter(scope.people_filter(), pk=person_id).exists():
        return HttpResponse(status=403)
    path = intake.attachment_paths.get(field)
    pattern = rf"hr/onboarding-materials/{intake.pk}/[0-9a-f]{{32}}\.(?:pdf|png|jpg)"
    if not isinstance(path, str) or not re.fullmatch(pattern, path):
        raise Http404
    try:
        file = default_storage.open(path, "rb")
    except FileNotFoundError:
        raise Http404 from None
    response = FileResponse(
        file,
        as_attachment=True,
        filename=f"{field}.{path.rsplit('.', 1)[1]}",
        content_type="application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response
