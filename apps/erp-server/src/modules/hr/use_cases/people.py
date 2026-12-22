from functools import partial

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError
from pydantic import ValidationError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.models import UserPersonLink
from modules.organization.services import lock_structure_mutation

from ..models import EmploymentAssignment, Person
from ..schemas import PersonInput, PersonUpdateInput
from .candidate_numbers import claim_person_number, lock_number_counter, mce_sequence


def require_people_admin(actor, operation="view_people", *, scopes=None):
    from modules.iam.services import business_permissions_enabled, require_business_permission

    if scopes is not None:
        if scopes["hr." + operation] == "none":
            raise PermissionDenied
        return
    if business_permissions_enabled():
        require_business_permission(actor, "hr." + operation)
    elif not actor or not actor.is_active or not actor.has_perm("hr.manage_people"):
        raise PermissionDenied


@transaction.atomic
def save_person(actor, data, *, person_id=None):
    from modules.iam.services import (
        business_authorization_summary,
        business_permissions_enabled,
    )

    lock_structure_mutation()
    granular = business_permissions_enabled()
    authorization = business_authorization_summary(actor, granular=True) if granular else None
    scopes = authorization["scopes"] if authorization is not None else None
    require_people = partial(require_people_admin, actor, scopes=scopes)
    require_people("view_people" if person_id is not None else "create_person")
    if granular and person_id is not None:
        # 结构锁内的同次新鲜求值；不重复查权限，不接受客户端或跨请求快照。
        scope = authorization["read_scopes"]["hr.view_people"]
        get_object_or_404(
            Person.objects.filter(scope.people_filter()).only("person_id"), pk=person_id
        )
    if person_id is None:
        data = validated(PersonInput, data)
    else:
        try:
            data = PersonUpdateInput.model_validate(data).model_dump(exclude_unset=True)
        except ValidationError:
            raise HttpError(422, "字段值不合法") from None
    person = (
        get_object_or_404(Person.objects.select_for_update(), pk=person_id)
        if person_id is not None
        else None
    )
    if person:
        data = {key: value for key, value in data.items() if getattr(person, key) != value}
        if granular:

            def require_target(operation):
                require_people(operation)
                scope = authorization["object_scopes"]["hr." + operation]
                if not Person.objects.filter(scope.people_filter(), pk=person.pk).exists():
                    raise PermissionDenied

            if set(data) - {"status"}:
                require_target("edit_person")
            if "status" in data:
                require_target("set_person_status")
        if not data:
            return person
    elif granular and data["status"] == "INACTIVE":
        require_people("set_person_status")
        if scopes["hr.set_person_status"] != "all":
            raise PermissionDenied
    before = {k: getattr(person, k) for k in data} if person else {}
    if (
        person
        and "employee_no" in data
        and person.employee_no != data["employee_no"]
        and UserPersonLink.objects.filter(person=person).exists()
    ):
        raise HttpError(409, "已关联人员的员工编号不可修改")
    if person and "employee_no" in data and person.employee_no != data["employee_no"]:
        references = _employee_no_references(person)
        if references:
            raise HttpError(
                409,
                f"员工编号已被{'、'.join(references)}按原编号引用，直接修改会使其失效，"
                "请联系管理员核对后处理",
            )
    if (
        person
        and person.status == "ACTIVE"
        and data.get("status") == "INACTIVE"
        and EmploymentAssignment.objects.filter(
            person=person, is_primary=True, status="ACTIVE", effective_to__isnull=True
        ).exists()
    ):
        raise HttpError(409, "存在当前任职，不能在人员编辑页直接停用")
    try:
        with transaction.atomic():
            if person:
                for key, value in data.items():
                    setattr(person, key, value)
                person.save(update_fields=[*data, "updated_at"])
            else:
                person = Person.objects.create(**data, person_type="INTERNAL")
            if "employee_no" in data:
                claim_person_number(person.employee_no, person.pk)
    except ValueError:
        raise HttpError(409, "员工编号已占用，请核对编号登记") from None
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
    identity_fields = {"name", "employee_no", "company", "company_id", "person_type", "status"}
    if not before or set(data) & identity_fields:
        from modules.integration import services as integration_services

        person_pk = person.pk
        transaction.on_commit(
            lambda: integration_services.request_auto_person_link([person_pk]), robust=True
        )
    return person


def _employee_no_references(person):
    """仍按原员工编号关联该人员、且没有改号同步路径的记录（P1-03 临时闸门）。

    飞书人员映射不在此列：保存后 request_auto_person_link 会按新编号重新核验。
    """
    from modules.iam.models import FeishuIdentity, LoginGrant
    from modules.integration.models import PersonnelAttachmentArchive

    from ..models import PersonInformationChange

    old = person.employee_no
    checks = [
        ("已审批的个人信息变更", PersonInformationChange.objects.filter(person=person)),
        ("人员附件归档", PersonnelAttachmentArchive.objects.filter(person=person)),
    ]
    if old:
        checks += [
            ("登录授权", LoginGrant.objects.filter(employee_no=old, is_active=True)),
            ("飞书登录身份", FeishuIdentity.objects.filter(employee_no=old, is_active=True)),
        ]
    return [label for label, query in checks if query.exists()]


def import_directory_people(records):
    """按员工编号写入人员主库。不创建登录授权，也不停用快照之外的人员。"""
    if not isinstance(records, list):
        raise ValueError("snapshot_incomplete")
    normalized = []
    seen, missing_employee_no, invalid = set(), 0, 0
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("snapshot_incomplete")
        employee_no = record.get("employee_no")
        name = record.get("name")
        status = record.get("status")
        if not isinstance(employee_no, str) or not isinstance(name, str):
            raise ValueError("snapshot_incomplete")
        employee_no = employee_no.strip()
        name = name.strip()
        if not employee_no:
            missing_employee_no += 1
            continue
        if (
            not name
            or len(employee_no) > 64
            or len(name) > 128
            or status not in {"ACTIVE", "INACTIVE"}
        ):
            invalid += 1
            continue
        if employee_no in seen:
            raise ValueError("identity_duplicate")
        seen.add(employee_no)
        normalized.append((employee_no, name, status))
    created = updated = unchanged = 0
    with transaction.atomic():
        lock_structure_mutation()
        existing = (
            {
                person.employee_no: person
                for person in Person.objects.select_for_update().filter(employee_no__in=seen)
            }
            if seen
            else {}
        )
        try:
            with transaction.atomic():
                counter = (
                    lock_number_counter() if any(mce_sequence(number) for number in seen) else None
                )
                for employee_no, name, status in normalized:
                    person = existing.get(employee_no)
                    if person is None:
                        person = Person.objects.create(
                            employee_no=employee_no,
                            name=name,
                            status=status,
                            person_type="INTERNAL",
                        )
                        claim_person_number(employee_no, person.pk, counter=counter)
                        created += 1
                    elif person.name != name or person.status != status:
                        person.name = name
                        person.status = status
                        person.save(update_fields=["name", "status", "updated_at"])
                        updated += 1
                    else:
                        unchanged += 1
        except IntegrityError:
            raise ValueError("identity_duplicate") from None
    return {
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "skipped_without_employee_no": missing_employee_no,
        "skipped_invalid": invalid,
    }
