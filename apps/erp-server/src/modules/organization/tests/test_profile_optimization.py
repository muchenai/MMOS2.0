"""用一份完整表单验证版本与停用维护，保护已有历史引用。"""

from datetime import date

import pytest
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation

from modules.organization import services
from modules.organization.models import Organization, Position

from .test_company_resources import roster as roster
from .test_foundation import department_data, position_data

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("kind", ["department", "position"])
@pytest.mark.parametrize("change", ["base", "extra", "both", "none"])
def test_one_complete_save_has_one_version_increment(roster, kind, change):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    data = department_data(r) if kind == "department" else position_data(r, d)
    save = (
        services.save_department_profile if kind == "department" else services.save_position_profile
    )
    row = d if kind == "department" else save(r.actor, data)
    start = row.version
    # 新请求编号只用于创建，编辑不应利用它绕过版本检查。
    data.update(idempotency_key=None, expected_version=start)
    if change in {"base", "both"}:
        data["name"] = "新名称"
    if change in {"extra", "both"}:
        data.update(remarks="新备注") if kind == "department" else data.update(
            validity_mode="ALWAYS_DISABLED"
        )
    key = {"department_id" if kind == "department" else "position_id": row.pk}
    updated = save(r.actor, data, **key)
    assert updated.version == start + (change != "none")
    if change != "none":
        with pytest.raises(HttpError) as exc:
            save(r.actor, data, **key)
        assert exc.value.status_code == 409


def test_existing_position_can_be_maintained_under_stopped_department(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    payload = position_data(r, d)
    p = services.save_position_profile(r.actor, payload)
    services.update_department(
        r.actor, d.pk, company_id=r.company.pk, expected_version=d.version, status="INACTIVE"
    )
    changed = services.save_position_profile(
        r.actor,
        payload
        | dict(
            name="更新岗位",
            validity_mode="ALWAYS_DISABLED",
            idempotency_key=None,
            expected_version=p.version,
        ),
        position_id=p.pk,
    )
    assert changed.version == p.version + 1
    assert not services.position_is_selectable(changed, date(2026, 11, 10))
    with pytest.raises(HttpError):
        services.save_position_profile(r.actor, position_data(r, d, name="不能新建"))
    other = services.save_department_profile(r.actor, department_data(r, name="其他部门"))
    another = services.save_position_profile(r.actor, position_data(r, other))
    with pytest.raises(HttpError):
        services.save_position_profile(
            r.actor, position_data(r, d, expected_version=another.version), position_id=another.pk
        )


def test_old_stopped_department_does_not_regain_eligibility(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    p = services.save_position_profile(r.actor, position_data(r, d))
    Organization.objects.filter(pk=d.pk).update(
        status="INACTIVE", assignment_access_preserved=False
    )
    with pytest.raises(HttpError):
        services.save_position_profile(
            r.actor, position_data(r, d, expected_version=p.version), position_id=p.pk
        )


def test_historical_deleted_child_still_protects_parent(roster):
    r = roster
    parent = services.save_department_profile(r.actor, department_data(r))
    child = services.save_department_profile(
        r.actor, department_data(r, parent_id=parent.pk, name="历史子部门")
    )
    grant_operation(r.person, "organization.delete_department")
    services.delete_structure_resource(
        r.actor, {"expected_version": child.version}, kind="department", object_id=child.pk
    )
    with pytest.raises(HttpError) as exc:
        services.delete_structure_resource(
            r.actor, {"expected_version": parent.version}, kind="department", object_id=parent.pk
        )
    assert exc.value.status_code == 409 and "下级" in exc.value.message


def test_unknown_position_mode_is_not_selectable(roster):
    d = services.save_department_profile(roster.actor, department_data(roster))
    p = Position(department=d, company=roster.company, validity_mode="UPSTREAM_UNKNOWN")
    assert not services.position_is_selectable(p, date(2026, 11, 10))


@pytest.mark.parametrize(
    "model,field", [(Organization, "status"), (Position, "status"), (Position, "validity_mode")]
)
def test_local_choices_reject_unknown_form_values(model, field):
    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError):
        model._meta.get_field(field).validate("UNKNOWN_SOURCE", None)
