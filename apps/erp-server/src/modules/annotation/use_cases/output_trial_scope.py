"""Trial-stage source scope; retained history is never deleted by this filter."""

from django.db.models import Q


def is_trial_project(project):
    return getattr(project, "status", None) == "TRIAL"


def is_trial_work(value):
    return isinstance(value, str) and value.strip() == "试标"


def trial_output_filter():
    return ~Q(project__status="TRIAL") | Q(work_type="试标")
