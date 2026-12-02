from django.db.models import Count

from ..models import RecruitmentDemand
from .trial_recruitment import _result


def execution_recruitment_demands(project_id):
    return [
        _result(row, confirmed_count=row.confirmed_count)
        for row in RecruitmentDemand.objects.filter(
            project_id=project_id, demand_type=RecruitmentDemand.DemandType.EXECUTION
        )
        .annotate(confirmed_count=Count("confirmed_people"))
        .order_by("-created_at", "-pk")
    ]
