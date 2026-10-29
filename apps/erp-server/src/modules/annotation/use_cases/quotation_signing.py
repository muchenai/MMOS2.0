"""Compatibility endpoint: signing writes belong to the project, never a quote."""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ..models import ProjectQuote


def confirm_quotation_signing(actor, quote_id, data):
    from ..services import project_signing

    quote = get_object_or_404(ProjectQuote, pk=quote_id, is_legacy=False)
    detail = project_signing(actor, quote.project_id)
    if not detail["can_manage"]:
        raise PermissionDenied
    raise HttpError(409, "签单已迁移至项目详情的客户标识与签单，请从该入口填写或修改")
