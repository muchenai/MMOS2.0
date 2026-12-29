"""REQ-0039 报价人效（件/人/小时）：报价保存当次提交值，项目保存当前值。

- 报价：只有计件报价可以填写；修改报价不改提交值，报价详情按本轮报价时的计价方式决定是否显示。
- 项目：首次计件报价生效时取得该轮提交值（含空值）；此后只由 PMO 在“编辑项目资料”中维护。
  修改报价把计价方式改离计件时直接清空，改回计件保持为空，不恢复旧值。
- 仅供结算查阅，不参与实际人效、理论产值、结算工时或金额计算。
"""

from ninja.errors import HttpError

from ..pricing import PricingMethod

PIECEWORK = PricingMethod.PIECEWORK.value
QUOTE_FIELDS = ("quoted_efficiency",)
_PIECEWORK_CACHE = "_quoted_efficiency_piecework"


def quoted_pricing_method(quote, events):
    """Pricing method the round was quoted with; amendments rewrite the same row in place."""
    for event in events:
        if event["action"] == "AMEND":
            return (event.get("before") or {}).get("pricing_method", quote.pricing_method)
    return quote.pricing_method


def quote_efficiency_projection(quote, events):
    visible = quoted_pricing_method(quote, events) == PIECEWORK
    return {
        "quoted_efficiency": quote.quoted_efficiency if visible else None,
        "quoted_efficiency_visible": visible,
    }


def draft_efficiency(pricing_method, value, *, explicit):
    """Only 计件 drafts keep a value; omitted or copied values follow the final method."""
    if pricing_method == PIECEWORK:
        return value
    if explicit and value is not None:
        raise HttpError(422, "仅计件报价可填写报价人效")
    return None


def piecework_project_ids(project_ids):
    """Projects whose current effective quote (latest SUCCEEDED round) is 计件."""
    from ..models import ProjectQuote

    ids = list(project_ids)
    if not ids:
        return set()
    rows = (
        ProjectQuote.objects.filter(project_id__in=ids, is_legacy=False, status="SUCCEEDED")
        .order_by("project_id", "-round", "-pk")
        .distinct("project_id")
        .values_list("project_id", "pricing_method")
    )
    return {project_id for project_id, method in rows if method == PIECEWORK}


def remember_piecework(projects, piecework_ids):
    for project in projects:
        setattr(project, _PIECEWORK_CACHE, not project.is_legacy and project.pk in piecework_ids)


def is_piecework_project(project):
    cached = getattr(project, _PIECEWORK_CACHE, None)
    if cached is None:
        cached = not project.is_legacy and project.pk in piecework_project_ids([project.pk])
        setattr(project, _PIECEWORK_CACHE, cached)
    return cached


def adopt_quoted_efficiency(project, quote):
    """首次计件报价生效时，项目取得该轮提交值；草稿、待审核和退回都不写入项目。"""
    from ..models import ProjectQuote

    if quote.status != "SUCCEEDED" or quote.pricing_method != PIECEWORK:
        return
    earlier = ProjectQuote.objects.filter(
        project_id=project.pk, is_legacy=False, status="SUCCEEDED"
    ).exclude(pk=quote.pk)
    if earlier.exists():
        return
    setattr(project, _PIECEWORK_CACHE, not project.is_legacy)
    if project.quoted_efficiency == quote.quoted_efficiency:
        return
    project.quoted_efficiency = quote.quoted_efficiency
    project.version += 1
    project.save(update_fields=["quoted_efficiency", "version", "updated_at"])


def release_quoted_efficiency(actor, project, *, previous_method, current_method):
    """修改报价把计价方式改离计件时直接清空项目当前值，并留一条原因日志。"""
    project.__dict__.pop(_PIECEWORK_CACHE, None)
    if (
        previous_method != PIECEWORK
        or current_method == PIECEWORK
        or project.quoted_efficiency is None
    ):
        return
    from modules.audit.services import record_business_operation

    from .access import project_snapshot

    before = project_snapshot(project)
    project.quoted_efficiency = None
    project.version += 1
    project.save(update_fields=["quoted_efficiency", "version", "updated_at"])
    record_business_operation(
        actor=actor,
        action="project.updated",
        object_type="project",
        object_id=project.pk,
        before=before,
        after=project_snapshot(project),
        reason=f"计价方式由计件改为{current_method}，报价人效随之清空",
    )


def efficiency_write_error(project, allowed):
    """Explain a rejected edit: non-piecework projects have no value to maintain."""
    from .access import BASIC_FIELDS

    if set(BASIC_FIELDS) <= set(allowed) and not is_piecework_project(project):
        return HttpError(409, "当前项目不是计件报价，不能维护报价人效")
    return HttpError(403, "你没有权限修改该项目的报价人效。")
