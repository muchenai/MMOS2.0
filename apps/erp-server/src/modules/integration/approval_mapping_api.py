from ninja import Query, Router

from erp_server.business import ERRORS

from . import services
from .dto.approval_mapping import ApprovalTargetMappingInput
from .dto.directory_review import MappingOut, MappingPage, SyncPageQuery

router = Router()


@router.get("/{config_id}/approval-mappings/{kind}", response={200: MappingPage, **ERRORS})
def approval_target_mappings(request, config_id: int, kind: str, query: Query[SyncPageQuery]):
    return services.approval_target_mappings(request.auth, config_id, kind, **query.model_dump())


@router.put("/{config_id}/approval-mappings/{kind}", response={200: MappingOut, **ERRORS})
def save_approval_target_mapping(
    request, config_id: int, kind: str, payload: ApprovalTargetMappingInput
):
    return services.save_approval_target_mapping(
        request.auth, config_id, kind, payload.model_dump()
    )
