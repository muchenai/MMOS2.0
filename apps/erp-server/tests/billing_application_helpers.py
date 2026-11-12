"""Arrange existing accepted fixtures through the real PMO application service."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission

from modules.annotation import services
from modules.annotation.models import AcceptanceBatch

INVOICE_URL = "/api/v1/annotation-projects/settlement/invoices/from-billing-application"


def arranged_invoice_payload(client, legacy_payload):
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="manage_billing_applications"
        )
    )
    batches = (
        AcceptanceBatch.objects.filter(approval_group_member__group_id=legacy_payload["group_id"])
        if "group_id" in legacy_payload
        else AcceptanceBatch.objects.filter(
            pk__in=[line["batch_id"] for line in legacy_payload["allocations"]]
        )
    )
    application = services.billing_application_create(
        actor,
        {
            "items": [
                {"acceptance_id": batch.pk, "version": batch.version}
                for batch in batches.order_by("pk")
            ],
            "idempotency_key": "arrange-" + legacy_payload["idempotency_key"],
            "reason": "PMO test arrangement",
        },
    )
    from modules.annotation.models import BillingApplication

    app = BillingApplication.objects.get(pk=application["id"])
    company_id = app.members.first().batch.project.company_id
    application = services.billing_application_confirm_company(
        actor,
        app.pk,
        {
            "company_id": company_id,
            "version": app.version,
            "idempotency_key": "confirm-" + legacy_payload["idempotency_key"],
        },
    )
    return {
        key: value
        for key, value in legacy_payload.items()
        if key not in {"project_id", "group_id", "amount", "allocations", "evidence_url"}
    } | {"application_id": application["id"], "version": application["version"]}
