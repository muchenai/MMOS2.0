"""Choose the revision once when creating a new business record."""

from django.conf import settings


def new_flow_revision():
    return settings.PROJECT_FLOW_REVISION


def unified_initiation_enabled():
    return settings.PROJECT_UNIFIED_INITIATION_ENABLED and new_flow_revision() == 7


def ordinary_review_required(application):
    if application.initiation_source:
        return application.details["initiation_entry"] == "PM"
    return application.project_type == "ORDINARY" and application.flow_revision >= 7


def editable_application_states(application):
    if application.initiation_source:
        return {"EDITING", "RETURNED", "WITHDRAWN"}
    # Ordinary withdrawals release the requirement; a fresh claim creates a new request.
    return {"EDITING", "RETURNED"}
