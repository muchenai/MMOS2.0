from ninja import Query, Router

from erp_server.business import ERRORS

from . import services
from .dto.approval_execution import (
    ApprovalExecutionConfiguration,
    ApprovalExecutionConfigurationPage,
    ApprovalExecutionInput,
    ApprovalExecutionJobPage,
    ApprovalExecutionPreflight,
    ApprovalExecutionRetryInput,
    ApprovalExecutionRetryResult,
    ApprovalExecutionTargetPage,
)
from .dto.directory_review import SyncPageQuery

router = Router(tags=["hr-approval-execution"])


@router.get("/configurations/{config_id}/jobs", response={200: ApprovalExecutionJobPage, **ERRORS})
def jobs(request, config_id: int, query: Query[SyncPageQuery]):
    return services.approval_execution_jobs(request.auth, config_id, **query.model_dump())


@router.get("/configurations", response={200: ApprovalExecutionConfigurationPage, **ERRORS})
def configurations(request):
    return services.approval_execution_configurations(request.auth)


@router.put("/configurations/{config_id}", response={200: ApprovalExecutionConfiguration, **ERRORS})
def save_configuration(request, config_id: int, payload: ApprovalExecutionInput):
    return services.save_approval_execution_configuration(
        request.auth, config_id, payload.model_dump()
    )


@router.get(
    "/configurations/{config_id}/preflight", response={200: ApprovalExecutionPreflight, **ERRORS}
)
def preflight(request, config_id: int, enabled_types: str | None = None):
    return services.approval_execution_preflight(
        request.auth, config_id, enabled_types=enabled_types
    )


@router.get(
    "/configurations/{config_id}/targets/{kind}",
    response={200: ApprovalExecutionTargetPage, **ERRORS},
)
def targets(request, config_id: int, kind: str, query: Query[SyncPageQuery]):
    return services.approval_execution_targets(request.auth, config_id, kind, **query.model_dump())


@router.post(
    "/instances/{instance_code}/retry", response={200: ApprovalExecutionRetryResult, **ERRORS}
)
def retry(request, instance_code: str, payload: ApprovalExecutionRetryInput):
    return services.retry_approval_execution(request.auth, instance_code, payload.model_dump())
