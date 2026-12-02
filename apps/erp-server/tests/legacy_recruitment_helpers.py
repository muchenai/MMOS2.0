from modules.hr.models import RecruitmentDemand


def seed_recruitment_demand(project, client, *, trial=None, headcount=1, dispatch_status="FAILED"):
    """构造切换前已存在的招聘需求，不通过已下线的写入口造数。"""
    return RecruitmentDemand.objects.create(
        demand_type="TRIAL" if trial else "EXECUTION",
        project=project,
        trial=trial,
        initiation_application=project.initiation,
        requested_by_id=int(client.session["_auth_user_id"]),
        headcount=headcount,
        requirement_text="历史招聘需求",
        idempotency_key=f"history-{project.pk}-{trial.pk if trial else 'execution'}",
        status="DRAFT",
        dispatch_status=dispatch_status,
    )
