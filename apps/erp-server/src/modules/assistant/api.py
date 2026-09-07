from ninja import Router, Schema

router = Router(tags=["assistant"])


class AssistantHealthSchema(Schema):
    status: str
    service: str
    actor_id: int


@router.get("/health", response=AssistantHealthSchema)
def health(request):
    """Verify that the session-protected assistant entrypoint is available."""

    return {
        "status": "ok",
        "service": "erp-assistant",
        "actor_id": request.user.pk,
    }
