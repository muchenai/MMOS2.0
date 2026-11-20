from datetime import date, datetime, time
from uuid import uuid5, NAMESPACE_URL
from django.db import transaction
from django.utils import timezone
from modules.hr.models import Person, EmploymentAssignment, Candidate, PendingOnboarding, OnboardingMaterialReceipt, OnboardingMaterialIntake, EmploymentContract, PersonnelChange
from modules.organization.models import Organization, Position, WorkLocation
from modules.iam.models import User, UserPersonLink, LoginGrant, FeishuIdentity
from modules.annotation.models import AttendanceMonth, AttendanceMonthChange, AttendanceMonthRow, AttendanceMonthEffective

actor=User.objects.get(pk=1)
tag="【测试】"
company=Organization.objects.filter(organization_type="COMPANY").order_by("pk").first()
department=Organization.objects.filter(company=company).exclude(pk=company.pk).order_by("pk").first() or company
position=Position.objects.filter(organization=department).order_by("pk").first()
location=WorkLocation.objects.order_by("pk").first()
now=timezone.now()
names=[
 ("完整在职","完整在职","FULL"),
 ("待入职","待入职","PENDING"),
 ("出勤合同","出勤合同","ATTENDANCE"),
 ("历史变动","历史变动","HISTORY"),
 ("待核对","待核对","REVIEW"),
]
created=[]
with transaction.atomic():
  for label, short, kind in names:
    source=f"local-test-person:{kind.lower()}:20261119"
    number=f"MCE-【测试】-20261119-{kind}"
    person=Person.objects.filter(employee_no=number).first()
    if not person:
      person=Person.objects.create(employee_no=number,name=f"{tag}{short}",company=company,organization=department,position=position,work_location_ref=location,employment_status=Person.EmploymentStatus.EMPLOYED if kind not in {"PENDING","REVIEW"} else Person.EmploymentStatus.PENDING_ONBOARDING,hire_date=date(2026,11,1),employment_type="FULL_TIME",job_level="P2")
      EmploymentAssignment.objects.get_or_create(person=person,is_primary=True,status="ACTIVE",effective_to__isnull=True,defaults={"company":company,"organization":department,"position":position,"work_location":location,"effective_from":date(2026,11,1),"job_level":"P2","changed_by":actor,"change_reason":f"{tag}本地测试"})
    candidate=Candidate.objects.filter(source_key=source).first()
    if not candidate:
      candidate=Candidate.objects.create(source_key=source,training_department=department,status="ACTIVE",details={"name":person.name,"employee_no":number,"role":"数据标注","project":f"{tag}招聘需求","recruiter":f"{tag}招聘联络人","recruitment_number":f"REC-{kind}-20261119","arrival_date":"2026-11-07","first_day_status":"培训中","local_training":{"day_1":{"outcome":"passed","passed_at":now.isoformat()},"day_2":{"outcome":"passed","passed_date":"2026-11-10"}}})
    case=PendingOnboarding.objects.filter(person=person,details__has_key="local_test_kind").first()
    if not case:
      case=PendingOnboarding.objects.create(person=person,details={"local_test_kind":kind,"recruitment_number":f"REC-{kind}-20261119","formal_candidate_source":source,"employee_no":number,"local_registered_at":now.isoformat(),"local_training":{"day_1":{"outcome":"passed"},"day_2":{"outcome":"passed"}}})
    intake=OnboardingMaterialIntake.objects.filter(candidate=candidate).first()
    if not intake:
      materials={"name":person.name,"gender":"女","phone":f"000-0000-{1000+len(created)}","address":f"{tag}测试地址","emergency_name":f"{tag}紧急联系人","emergency_relationship":"朋友","emergency_phone":"000-0000-1999","education":"本科","school":f"{tag}测试大学","major":"数据科学","graduation":"2026年6月","english":"CET4"}
      if kind=="PENDING": materials.pop("education"); materials.pop("school")
      intake=OnboardingMaterialIntake.objects.create(candidate=candidate,recruitment_number=f"REC-{kind}-20261119",token_digest=(f"{person.pk:064x}")[-64:],issued_by=actor,expires_at=now,submitted_at=now,materials=materials)
      receipt=OnboardingMaterialReceipt.objects.create(source_submission_key=f"public-form:{intake.pk}",recruitment_number=intake.recruitment_number,candidate=candidate,onboarding=case,bound_person=person,match_status="MATCHED")
      intake.receipt=receipt; intake.save(update_fields=["receipt"])
    if kind=="REVIEW":
      PendingOnboarding.objects.create(person=person,details={"local_test_kind":"REVIEW-CONFLICT","formal_candidate_source":source,"recruitment_number":"REC-REVIEW-OTHER"})
    if kind=="HISTORY" and not PersonnelChange.objects.filter(idempotency_key=f"local-test-{kind}").exists():
      change=PersonnelChange.objects.create(person=person,company=company,change_type="POSITION_TRANSFER",effective_at=timezone.now(),status="APPLIED",idempotency_key=f"local-test-{kind}",details={"source":"【测试】本地结构化异动"})
      current=EmploymentAssignment.objects.filter(person=person,is_primary=True,status="ACTIVE",effective_to__isnull=True).first()
      if current: current.status="CLOSED"; current.effective_to=date(2026,11,14); current.save(update_fields=["status","effective_to","updated_at"])
      EmploymentAssignment.objects.get_or_create(person=person,effective_from=date(2026,11,15),defaults={"company":company,"organization":department,"position":position,"work_location":location,"job_level":"P3","changed_by":actor,"source_change_id":change.pk,"change_reason":"【测试】岗位变动"})
    if kind in {"FULL","ATTENDANCE","HISTORY"}:
      contract=EmploymentContract.objects.filter(details__person_id=str(person.pk),details__source="hr_historical_material").first()
      if not contract:
        EmploymentContract.objects.create(status="ACTIVE",details={"source":"hr_historical_material","person_id":str(person.pk),"contract_number":f"CONTRACT-【测试】-20261119-{kind}","contract_type":"劳动合同","contract_form":"固定期限","affiliation":"公司","signed_at":now.isoformat(),"terms":{"term_type":"fixed","starts_on":"2026-11-01","ends_on":"2027-10-31"}})
    if kind=="ATTENDANCE":
      month=date(2026,11,1)
      am,_=AttendanceMonth.objects.get_or_create(owner_pm=person,month=month)
      ch,_=AttendanceMonthChange.objects.get_or_create(month=am,idempotency_key=uuid5(NAMESPACE_URL, "local-test-attendance-20261119"),defaults={"actor":actor,"submitted_at":now,"status":"APPLIED","finished_at":now})
      row=AttendanceMonthRow.objects.filter(change=ch,person=person).first()
      if not row:
        row=AttendanceMonthRow.objects.create(change=ch,ordinal=1,department=department,person=person,employee_no=number,name=person.name,role="正式员工",values={"attendance_days":"20","late_count":"1","absence_days":"0"},raw_values={"source":"【测试】本地出勤"})
      AttendanceMonthEffective.objects.get_or_create(month=am,department=department,person=person,row=row,defaults={"values":row.values,"effective_at":now,"submitted_at":now})
    if kind=="FULL":
      u=User.objects.filter(username="local-test-full-20261119").first() or User.objects.create(username="local-test-full-20261119",is_active=True)
      UserPersonLink.objects.get_or_create(user=u,defaults={"person":person,"created_by":actor})
      LoginGrant.objects.get_or_create(user=u,defaults={"tenant_key":"local-test","employee_no":number,"display_name":person.name})
      FeishuIdentity.objects.get_or_create(user=u,app_id="local-test-hr",tenant_key="local-test",open_id=f"local-open-{person.pk}",employee_no=number)
    created.append((label,person.pk,number))
for item in created: print("|".join(map(str,item)))
