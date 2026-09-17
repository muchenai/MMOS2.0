from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.models import UserPersonLink

from ..models import Person
from ..schemas import PersonInput


def require_people_admin(actor):
    if not actor.is_active or not actor.has_perm("hr.manage_people"):
        raise PermissionDenied


def people_page(actor, *, search="", offset=0, limit=50):
    require_people_admin(actor)
    rows = Person.objects.filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
    return {
        "count": rows.count(),
        "items": list(rows.order_by("person_id")[offset : offset + limit]),
    }


@transaction.atomic
def save_person(actor, data, *, person_id=None):
    require_people_admin(actor)
    data = validated(PersonInput, data)
    person = (
        get_object_or_404(Person.objects.select_for_update(), pk=person_id)
        if person_id is not None
        else None
    )
    before = {k: getattr(person, k) for k in data} if person else {}
    if (
        person
        and person.employee_no != data["employee_no"]
        and UserPersonLink.objects.filter(person=person).exists()
    ):
        raise HttpError(409, "已关联人员的员工编号不可修改")
    try:
        with transaction.atomic():
            if person:
                for key, value in data.items():
                    setattr(person, key, value)
                person.save()
            else:
                person = Person.objects.create(**data, person_type="INTERNAL")
    except IntegrityError:
        raise HttpError(409, "员工编号已存在") from None
    record_business_operation(
        actor=actor,
        action="person.updated" if before else "person.created",
        object_type="person",
        object_id=person.pk,
        before=before,
        after=data,
    )
    return person
