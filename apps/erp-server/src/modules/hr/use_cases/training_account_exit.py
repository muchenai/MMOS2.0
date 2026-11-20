"""Persist account exit work separately from the terminated onboarding and the payable."""

from modules.audit.services import record_business_operation

from ..models import OnboardingAccountRequest, TrainingAccountExit

State = TrainingAccountExit.State


def _account_state(row, request):
    bound = row.details.get("feishu_account", {})
    if bound:
        if bound.get("activation_status") == "activated" and bound.get("checked_at"):
            return State.AWAITING_APPROVAL
        if bound.get("activation_status") == "waiting" and bound.get("checked_at"):
            return State.PENDING_CLEANUP
        return State.VERIFY_ACTIVATION
    if request and (request.receipt_open_id or request.open_id):
        return State.VERIFY_ACTIVATION
    if request and request.sent_at:
        return State.VERIFY_ACCOUNT
    if not row.details.get("formal_candidate_source"):
        simulated = row.details.get("local_account", {}).get("status")
        if simulated == "activated":
            return State.AWAITING_APPROVAL
        if simulated == "created":
            return State.PENDING_CLEANUP
    return None


def stop_training_account_work(row, actor):
    request = OnboardingAccountRequest.objects.select_for_update().filter(onboarding=row).first()
    if (
        request
        and not request.open_id
        and request.state != OnboardingAccountRequest.State.BOUND
        and request.issue != "case_stopped"
    ):
        before = request.state
        request.state = (
            OnboardingAccountRequest.State.UNKNOWN
            if request.sent_at
            else OnboardingAccountRequest.State.REVIEW
        )
        request.issue, request.lease, request.next_check_at = "case_stopped", None, None
        request.save(update_fields=["state", "issue", "lease", "next_check_at", "updated_at"])
        record_business_operation(
            actor=actor,
            action="onboarding.training_account_request_stopped",
            object_type="onboarding_account_request",
            object_id=request.pk,
            before={"state": before},
            after={"state": request.state, "onboarding_id": row.pk},
        )
    state = _account_state(row, request)
    if state is None:
        return TrainingAccountExit.objects.filter(onboarding=row).exists()
    followup, created = TrainingAccountExit.objects.get_or_create(
        onboarding=row,
        defaults={"account_request": request, "requested_by": actor, "state": state},
    )
    if created:
        record_business_operation(
            actor=actor,
            action="onboarding.training_account_exit_started",
            object_type="training_account_exit",
            object_id=followup.pk,
            after={"state": state, "onboarding_id": row.pk},
        )
    return True


def observe_late_account_receipt(request):
    pending = (
        TrainingAccountExit.objects.select_for_update()
        .filter(
            onboarding_id=request.onboarding_id,
            account_request=request,
            state=State.VERIFY_ACCOUNT,
        )
        .first()
    )
    if pending:
        pending.state = State.VERIFY_ACTIVATION
        pending.save(update_fields=["state", "updated_at"])
        record_business_operation(
            actor=None,
            action="onboarding.training_account_exit_receipt_observed",
            object_type="training_account_exit",
            object_id=pending.pk,
            before={"state": State.VERIFY_ACCOUNT},
            after={"state": pending.state},
        )


def training_account_exit_view(followup):
    return {
        "id": followup.pk,
        "state": followup.state,
        "created_at": followup.created_at,
        "updated_at": followup.updated_at,
    }
