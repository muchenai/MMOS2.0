from datetime import date

import pytest
from django.contrib.auth.models import Group, Permission
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import Person
from modules.iam.models import AuthorizationBinding, FeishuIdentity, PermissionScope, RoleProfile
from modules.payroll import services as payroll

MONTH = date(2026, 12, 1)


@pytest.fixture
def editor(settings, client):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    attach_company_fixture(person)
    grant_operation(person, "hr.view_people", "all")
    grant_operation(person, "hr.maintain_monthly_cost_label", "self")
    login(client, actor)
    return actor, person


def login(client, actor):
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()


@pytest.mark.django_db
@pytest.mark.parametrize("delivery_line", [None, "职能"])
def test_exempt_fill_and_later_corrections_require_confirmation_without_scope(
    editor, client, delivery_line
):
    _, person = editor
    if delivery_line:
        services.import_monthly_cost_label(
            person_id=person.pk,
            month=MONTH,
            label="",
            delivery_line=delivery_line,
            source_record_id="rec-functional",
        )
    detail = client.get(f"/api/v1/hr/people/{person.pk}").json()["monthly_cost_label"]
    assert detail["status"] == "EXEMPT"
    assert detail["requires_functional_confirmation"] is True

    url = f"/api/v1/hr/people/{person.pk}/monthly-cost-label"
    audits = BusinessOperation.objects.filter(
        action="person.monthly_cost_label_corrected", after__functional_override=True
    )
    for count, (month, old, new) in enumerate(
        [("2026-12-01", "", "L0"), ("2026-12-01", "L0", "L1"), ("2027-01-01", "L1", "L2")]
    ):
        current = client.get(url, {"month": month}).json()
        assert current["label"] == old
        assert current["requires_functional_confirmation"] is True
        body = {
            "month": month,
            "label": new,
            "expected_version": current["version"],
            "reason": "追溯历史交付错账",
        }
        rejected = client.put(url, body, content_type="application/json")
        assert rejected.status_code == 409
        assert "归属职能部门" in rejected.json()["detail"]
        assert client.get(url, {"month": month}).json() == current
        assert audits.count() == count
        body["confirm_functional_override"] = True
        saved = client.put(url, body, content_type="application/json")
        assert saved.status_code == 200
        assert saved.json()["label"] == new
        assert saved.json()["requires_functional_confirmation"] is True
        assert audits.count() == count + 1


@pytest.mark.django_db
def test_grade_carries_forward_until_next_confirmation_and_rejects_stale_edits(editor, client):
    _, person = editor
    url = f"/api/v1/hr/people/{person.pk}/monthly-cost-label"
    december = services.import_monthly_cost_label(
        person_id=person.pk,
        month=MONTH,
        label="L3",
        delivery_line="方言交付线",
        source_record_id="rec3",
    )
    january = {"month": "2027-01-01"}
    inherited = client.get(url, january)
    assert inherited.status_code == 200
    assert inherited.json() == {**december, **january, "requires_functional_confirmation": False}
    february = {
        "month": "2027-02-01",
        "label": "PM",
        "expected_version": december["version"],
        "reason": "二月项目经理标签纠错",
    }
    assert client.put(url, february, content_type="application/json").status_code == 200
    corrected = client.put(
        url,
        {
            **january,
            "label": "QA",
            "expected_version": december["version"],
            "reason": "一月质检组长标签纠错",
        },
        content_type="application/json",
    )
    assert corrected.status_code == 200
    assert (
        client.put(
            url,
            {
                **january,
                "label": "L4",
                "expected_version": december["version"],
                "reason": "一月过期版本重复提交",
            },
            content_type="application/json",
        ).status_code
        == 409
    )
    assert client.get(url, {"month": "2026-12-01"}).json()["label"] == "L3"
    assert client.get(url, january).json()["label"] == "QA"
    assert client.get(url, {"month": "2027-03-01"}).json()["label"] == "PM"
    assert client.get(url, {"month": "2026-11-01"}).status_code == 422


@pytest.mark.django_db
def test_source_and_manual_precedence(editor, client):
    _, person = editor
    first, second = list(payroll.december_cost_labels())[:2]
    source = dict(
        person_id=person.pk, month=MONTH, delivery_line="方言交付线", source_record_id="rec-one"
    )
    imported = services.import_monthly_cost_label(**source, label=first)
    assert imported["source"] == "FEISHU"
    url = f"/api/v1/hr/people/{person.pk}/monthly-cost-label"
    body = {
        "month": str(MONTH),
        "expected_version": imported["version"],
        "label": second,
        "reason": "手工纠错覆盖飞书导入",
    }
    response = client.put(url, body, content_type="application/json")
    assert response.status_code == 200, response.content
    saved = response.json()
    assert saved["source"] == "MANUAL" and saved["label"] == second
    replay = client.put(url, body, content_type="application/json")
    assert replay.status_code == 200 and replay.json() == saved
    assert (
        client.put(url, {**body, "label": first}, content_type="application/json").status_code
        == 409
    )
    imported = services.import_monthly_cost_label(**source, label="")
    assert imported["label"] == second and not imported["pending"]
    assert services.monthly_cost_labels([person.pk], date(2026, 11, 1)) == {}


@pytest.mark.django_db
def test_pending_filter_and_object_authority(editor, client):
    _, person = editor
    other = Person.objects.create(name="测试职能", company=person.company)
    for row, line in ((person, "方言交付线"), (other, "职能")):
        services.import_monthly_cost_label(
            person_id=row.pk,
            month=MONTH,
            label="",
            delivery_line=line,
            source_record_id=f"rec-{row.pk}",
        )
    page = client.get("/api/v1/hr/people", {"cost_label_pending": "true"}).json()
    assert page["count"] == 1 and page["items"][0]["person_id"] == person.pk
    assert page["items"][0]["monthly_cost_label"]["pending"] is True
    assert not client.get(f"/api/v1/hr/people/{other.pk}").json()["can_edit_monthly_cost_label"]
    denied = client.put(
        f"/api/v1/hr/people/{other.pk}/monthly-cost-label",
        {
            "month": str(MONTH),
            "expected_version": 1,
            "label": list(payroll.december_cost_labels())[0],
            "reason": "测试越权修改他人标签",
        },
        content_type="application/json",
    )
    assert denied.status_code in (403, 404)


@pytest.mark.django_db
def test_delivery_line_change_marks_empty_result_stale_and_leaves_audit(editor):
    _, person = editor
    source = dict(person_id=person.pk, month=MONTH, label="", source_record_id="rec-l")
    first = services.import_monthly_cost_label(**source, delivery_line="职能")
    assert not first["pending"]
    changed = services.import_monthly_cost_label(**source, delivery_line="通用评测交付线")
    assert changed["pending"] and changed["version"] == first["version"] + 1
    audit = BusinessOperation.objects.filter(action="person.monthly_cost_label_imported").latest(
        "id"
    )
    assert not audit.before["pending"] and audit.after["pending"]
    assert "affected_project_ids" in audit.after and "recalculation_id" in audit.after
    assert services.import_monthly_cost_label(**source, delivery_line="通用评测交付线") == changed
    assert (
        BusinessOperation.objects.filter(action="person.monthly_cost_label_imported").count() == 2
    )


@pytest.mark.django_db
@pytest.mark.parametrize("role_name", ["人事", "财务", "PMO"])
def test_role_write_intersects_existing_people_scope(client, settings, role_name):
    activate_granular_permissions()
    actor, employee = create_ready_actor(settings)
    attach_company_fixture(employee)
    login(client, actor)
    target = Person.objects.create(name="范围外", company=employee.company)
    role = RoleProfile.objects.create(group=Group.objects.create(name=role_name))
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=employee, reason="测试原范围"
    )
    for code, scope in (("view_people", "self"), ("maintain_monthly_cost_label", "all")):
        permission = Permission.objects.get(content_type__app_label="hr", codename=code)
        role.permissions.add(permission)
        PermissionScope.objects.create(binding=binding, permission=permission, scope=scope)
    body = dict(
        month=str(MONTH),
        label="QA",
        expected_version=0,
        reason="测试授权范围人工纠错",
        confirm_functional_override=True,
    )
    url = f"/api/v1/hr/people/{employee.pk}/monthly-cost-label"
    assert client.get(f"/api/v1/hr/people/{employee.pk}").json()["can_edit_monthly_cost_label"]
    assert client.put(url, body, content_type="application/json").status_code == 200
    assert client.get(f"/api/v1/hr/people/{target.pk}").status_code == 404
    assert (
        client.put(
            f"/api/v1/hr/people/{target.pk}/monthly-cost-label",
            body,
            content_type="application/json",
        ).status_code
        == 404
    )
    role.permissions.remove(permission)
    body.update(label="PA", expected_version=1)
    assert not client.get(f"/api/v1/hr/people/{employee.pk}").json()["can_edit_monthly_cost_label"]
    denied = client.put(url, body, content_type="application/json")
    assert denied.status_code in (403, 404)
    assert services.monthly_cost_labels([employee.pk], MONTH)[employee.pk]["label"] == "QA"


@pytest.mark.django_db
def test_import_requires_unique_source_owner_and_recognised_december_label(editor):
    _, person = editor
    source = dict(
        person_id=person.pk,
        month=MONTH,
        label="L0",
        source_record_id="rec-identity",
        delivery_line="",
    )
    expected = services.import_monthly_cost_label(**source)
    other = Person.objects.create(name="另一个档案", company=person.company)
    for changes, status in (
        ({"person_id": other.pk}, 409),
        ({"source_record_id": "another"}, 409),
        ({"month": date(2027, 1, 1)}, 422),
        ({"label": "未知"}, 422),
    ):
        with pytest.raises(HttpError) as error:
            services.import_monthly_cost_label(**{**source, **changes})
        assert error.value.status_code == status
    assert services.monthly_cost_labels([other.pk, person.pk], MONTH) == {person.pk: expected}


@pytest.mark.django_db
def test_batch_invalidates_distinct_changed_people_once_and_audits_together(editor, monkeypatch):
    from modules.annotation import services as annotation

    _, person = editor
    invalidations = []
    invalidate = annotation.invalidate_person_cost_labels

    def count_invalidation(person_ids, month, *, until_month=None):
        invalidations.append((person_ids, month))
        return invalidate(person_ids, month, until_month=until_month)

    monkeypatch.setattr(annotation, "invalidate_person_cost_labels", count_invalidation)
    second = Person.objects.create(name="另一成员", company=person.company)
    third = Person.objects.create(name="职能成员", company=person.company)
    with services.monthly_cost_label_import_batch(month=MONTH, batch_id=12) as apply:
        apply(person_id=person.pk, label="L1", delivery_line="方言交付线", source_record_id="rec1")
        with pytest.raises(HttpError):
            apply(person_id=second.pk, label="L2", delivery_line="职能", source_record_id="rec1")
        apply(person_id=second.pk, label="", delivery_line="多语种交付线", source_record_id="rec2")
        apply(person_id=third.pk, label="", delivery_line="职能", source_record_id="rec3")
        assert not invalidations
    assert invalidations == [([person.pk, second.pk], MONTH)]
    audits = BusinessOperation.objects.filter(action="person.monthly_cost_label_imported")
    assert audits.count() == 3
    assert all(row.after["batch_id"] == 12 for row in audits)


@pytest.mark.django_db
def test_payroll_write_rejects_stale_version_after_hr_correction(editor):
    """薪资写入携带读到的版本时，不能静默覆盖人事随后做的修改（P1-16）。"""
    actor, person = editor
    imported = services.import_monthly_cost_label(
        person_id=person.pk,
        month=MONTH,
        label="L3",
        delivery_line="方言交付线",
        source_record_id="rec-payroll-version",
    )
    seen_by_payroll = imported["version"]
    corrected = services.save_person_monthly_cost_label(
        actor,
        person.pk,
        month=MONTH,
        label="L4",
        expected_version=seen_by_payroll,
        reason="人事人工修正成本级别",
    )
    with pytest.raises(HttpError) as error:
        services.apply_payroll_monthly_cost_label(
            person_id=person.pk,
            month=MONTH,
            label="L2",
            expected_version=seen_by_payroll,
            source="AUTO_STANDARD",
        )
    assert error.value.status_code == 409
    assert services.monthly_cost_labels([person.pk], MONTH)[person.pk]["label"] == "L4"

    applied = services.apply_payroll_monthly_cost_label(
        person_id=person.pk,
        month=MONTH,
        label="L2",
        expected_version=corrected["version"],
        source="AUTO_STANDARD",
    )
    assert applied["label"] == "L2"
    assert applied["version"] > corrected["version"]
    audit = BusinessOperation.objects.filter(
        object_type="person_monthly_cost_label", after__write_source="PAYROLL:AUTO_STANDARD"
    ).get()
    assert (audit.before["label"], audit.after["label"]) == ("L4", "L2")


@pytest.mark.django_db
def test_payroll_write_without_version_keeps_legacy_behaviour(editor):
    _, person = editor
    services.import_monthly_cost_label(
        person_id=person.pk,
        month=MONTH,
        label="L3",
        delivery_line="方言交付线",
        source_record_id="rec-payroll-legacy",
    )
    applied = services.apply_payroll_monthly_cost_label(
        person_id=person.pk, month=MONTH, label="L1"
    )
    assert applied["label"] == "L1"
    assert BusinessOperation.objects.filter(after__write_source="PAYROLL:PAYROLL").count() == 1


@pytest.mark.django_db
def test_payroll_write_rejects_unknown_source(editor):
    _, person = editor
    with pytest.raises(HttpError) as error:
        services.apply_payroll_monthly_cost_label(
            person_id=person.pk, month=MONTH, label="L1", source="HR"
        )
    assert error.value.status_code == 422
    assert not services.monthly_cost_labels([person.pk], MONTH)


@pytest.mark.django_db
def test_special_plan_label_is_audited_without_project_recalculation(editor, monkeypatch):
    from modules.annotation import services as annotation

    _, person = editor
    invalidations = []
    monkeypatch.setattr(
        annotation,
        "invalidate_person_cost_labels",
        lambda *args, **kwargs: invalidations.append(args) or {"recalculation_id": None},
    )
    services.apply_payroll_monthly_cost_label(
        person_id=person.pk,
        month=MONTH,
        label="特殊方案A",
        allow_special=True,
        source="SPECIAL_PLAN",
    )
    assert not invalidations
    audit = BusinessOperation.objects.get(after__write_source="PAYROLL:SPECIAL_PLAN")
    assert audit.after["label"] == "特殊方案A"
