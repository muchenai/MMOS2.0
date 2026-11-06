from ninja import Router

from erp_server.business import ERRORS

from . import services
from .dto.runtime_status import SystemRuntimeStatus

router = Router()


@router.get("", response={200: SystemRuntimeStatus, **ERRORS}, operation_id="system_runtime_status")
def system_runtime_status(request):
    return services.system_runtime_status(request.auth)
