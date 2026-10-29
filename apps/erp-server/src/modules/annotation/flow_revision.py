"""Choose the revision once when creating a new business record."""

from django.conf import settings


def new_flow_revision():
    return settings.PROJECT_FLOW_REVISION


def ordinary_review_required(application):
    return application.project_type == "ORDINARY" and application.flow_revision >= 7


def editable_application_states(application):
    # Ordinary withdrawals release the requirement; a fresh claim creates a new request.
    return {"EDITING", "RETURNED"}
