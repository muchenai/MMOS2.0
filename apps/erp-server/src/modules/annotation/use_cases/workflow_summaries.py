"""工作台全量统计：复用列表权限，不受列表搜索、阶段或分页影响。"""

from django.db.models import Count, Q

from ..models import ProjectTrial, TrialStatus
from .access import visible_projects
from .applications import visible_applications


def application_summary(actor):
    return visible_applications(actor).aggregate(
        visible=Count("pk"),
        pending=Count("pk", filter=Q(status="SUBMITTED")),
        my_drafts=Count("pk", filter=Q(actor=actor, status="EDITING")),
        my_returned=Count("pk", filter=Q(actor=actor, status="RETURNED")),
    )


def trial_summary(actor):
    return ProjectTrial.objects.filter(project__in=visible_projects(actor)).aggregate(
        in_progress=Count("pk", filter=Q(status=TrialStatus.IN_PROGRESS)),
        retrospective=Count("pk", filter=Q(status=TrialStatus.RETROSPECTIVE)),
        succeeded=Count("pk", filter=Q(status=TrialStatus.SUCCEEDED)),
        failed=Count("pk", filter=Q(status=TrialStatus.FAILED)),
    )
