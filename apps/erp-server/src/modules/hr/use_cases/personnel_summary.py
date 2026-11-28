"""人员业务日期引用已确认培训，特殊计划承接原培养计划标签。"""

from datetime import date

from django.db.models.fields.json import KeyTextTransform

from ..models import PendingOnboarding, Person, ProjectTrainingEnrollment


def special_plan_labels(value):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value or any(not isinstance(item, str) for item in value):
        return None
    values = [item.strip() for item in value if item.strip()]
    if not values:
        return None
    return list(dict.fromkeys(item for item in values if item != "无"))


def confirmed_candidate_dates(candidate):
    enrollment = ProjectTrainingEnrollment.objects.filter(candidate=candidate).first()
    if enrollment:
        return enrollment.started_on
    value = candidate.details.get("local_training", {}).get("schedule", {}).get("day_one")
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def refresh_candidate_person_summary(candidate):
    labels = special_plan_labels(candidate.details.get("training_plan"))
    if labels is None:
        return
    cases = PendingOnboarding.objects.annotate(
        training_candidate=KeyTextTransform("local_training_candidate_id", "details")
    ).filter(training_candidate=str(candidate.pk))
    # Ambiguous historical links require reconciliation before changing a person's tags.
    if cases.count() != 1:
        return
    Person.objects.filter(pk__in=cases.values("person_id")).exclude(special_plans=labels).update(
        special_plans=labels
    )
