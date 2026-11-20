from django.db import transaction
from modules.annotation.models import AttendanceMonthEffective, AttendanceMonthRow, AttendanceMonthChange, AttendanceMonth
from modules.hr.models import EmploymentContract, OnboardingMaterialIntake, OnboardingMaterialReceipt, PendingOnboarding, CandidateNumberReservation, Candidate, EmploymentAssignment, PersonnelChange, Person
from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink, User

with transaction.atomic():
    people = list(Person.objects.filter(employee_no__startswith='MCE-【测试】-20261119-'))
    ids = [p.pk for p in people]
    AttendanceMonthEffective.objects.filter(person_id__in=ids).delete()
    AttendanceMonthRow.objects.filter(person_id__in=ids).delete()
    AttendanceMonth.objects.filter(owner_pm_id__in=ids).delete()
    AttendanceMonthChange.objects.filter(month__owner_pm_id__in=ids).delete()
    EmploymentContract.objects.filter(details__person_id__in=[str(pk) for pk in ids]).delete()
    intakes = list(OnboardingMaterialIntake.objects.filter(receipt__bound_person_id__in=ids))
    OnboardingMaterialIntake.objects.filter(pk__in=[x.pk for x in intakes]).delete()
    OnboardingMaterialReceipt.objects.filter(bound_person_id__in=ids).delete()
    PendingOnboarding.objects.filter(person_id__in=ids).delete()
    CandidateNumberReservation.objects.filter(person_id__in=ids).delete()
    Candidate.objects.filter(source_key__startswith='local-test-person:').delete()
    EmploymentAssignment.objects.filter(person_id__in=ids).delete()
    PersonnelChange.objects.filter(person_id__in=ids, idempotency_key__startswith='local-test-').delete()
    for link in UserPersonLink.objects.filter(person_id__in=ids):
        user_id=link.user_id
        link.delete()
        FeishuIdentity.objects.filter(user_id=user_id, app_id='local-test-hr').delete()
        LoginGrant.objects.filter(user_id=user_id).delete()
        User.objects.filter(pk=user_id, username='local-test-full-20261119').delete()
    Person.objects.filter(pk__in=ids).delete()
print('removed', len(ids))
