"""把外部人员主库已核实事实幂等补齐到 Person，不覆盖 MMOS 内已确认流程事实。"""

from ..models import PendingOnboarding, Person, PersonnelChange, ProbationConversion


def sync_person_fields_from_verified_facts(person_facts, *, now):
    """根据已核实快照事实幂等补齐 Person 基础字段。"""
    if not person_facts:
        return 0
    facts_by_person_id = dict(person_facts)
    person_ids = list(facts_by_person_id)
    people = list(
        Person.objects.filter(pk__in=person_ids).only(
            "pk",
            "hire_date",
            "probation_start_date",
            "employment_type",
            "probation_status",
            "updated_at",
        )
    )
    if not people:
        return 0
    applied_probation_ids = set(
        ProbationConversion.objects.filter(person_id__in=person_ids, status="APPLIED").values_list(
            "person_id", flat=True
        )
    ) | set(
        PersonnelChange.objects.filter(
            person_id__in=person_ids,
            change_type="PROBATION_CONVERSION",
            status__in=["APPLIED", "COMPENSATION_REQUIRED"],
        ).values_list("person_id", flat=True)
    )
    probation_change_ids = set(
        PersonnelChange.objects.filter(
            person_id__in=person_ids,
            change_type="PROBATION_CONVERSION",
        ).values_list("person_id", flat=True)
    )
    onboarding_person_ids = set(
        PendingOnboarding.objects.filter(person_id__in=person_ids).values_list(
            "person_id", flat=True
        )
    )
    updated_people = []
    changed_field_names = set()
    for person in people:
        facts = facts_by_person_id[person.pk]
        had_hire_date = person.hire_date is not None
        person_changed = []
        if person.hire_date is None and facts["hire_date"] is not None:
            person.hire_date = facts["hire_date"]
            person_changed.append("hire_date")
        if person.probation_start_date is None and facts["probation_start_date"] is not None:
            person.probation_start_date = facts["probation_start_date"]
            person_changed.append("probation_start_date")
        extracted_type = facts["employment_type"]
        if extracted_type:
            current_type = (person.employment_type or "").strip()
            if not current_type or (
                current_type == "FULL_TIME"
                and extracted_type != "FULL_TIME"
                and person.pk not in onboarding_person_ids
                and not had_hire_date
            ):
                person.employment_type = extracted_type
                person_changed.append("employment_type")
        extracted_probation = facts["probation_status"]
        if (
            extracted_probation
            in (Person.ProbationStatus.PROBATION, Person.ProbationStatus.REGULAR)
            and person.pk not in applied_probation_ids
        ):
            if person.probation_status == Person.ProbationStatus.UNKNOWN:
                person.probation_status = extracted_probation
                person_changed.append("probation_status")
            elif (
                extracted_probation == Person.ProbationStatus.REGULAR
                and person.probation_status == Person.ProbationStatus.PROBATION
                and person.pk not in probation_change_ids
                and person.pk not in onboarding_person_ids
            ):
                person.probation_status = Person.ProbationStatus.REGULAR
                person_changed.append("probation_status")
        if person_changed:
            person.updated_at = now
            updated_people.append(person)
            changed_field_names.update(person_changed)
    if updated_people:
        changed_field_names.add("updated_at")
        Person.objects.bulk_update(updated_people, sorted(changed_field_names), batch_size=500)
    return len(updated_people)
