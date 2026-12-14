import pytest
from django.core.exceptions import PermissionDenied

from modules.audit import services as audit_services
from modules.hr.models import Person
from modules.iam import services
from modules.iam.models import LoginGrant, User, UserPersonLink

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def sso(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_names_use_explicit_links_without_matching_same_numeric_person_id(
    django_assert_num_queries,
):
    user = User.objects.create(username="feishu_technical", first_name="账号姓名")
    grant_user = User.objects.create(username="feishu_other")
    LoginGrant.objects.create(
        user=grant_user, tenant_key="names", employee_no="G1", display_name="飞书姓名"
    )
    person = Person.objects.create(employee_no="LINKED", name="人员主库姓名")
    unlinked = User.objects.create(username="unmaintained")
    while Person.objects.filter(pk=unlinked.pk).exists():
        unlinked = User.objects.create(username=f"unmaintained_{unlinked.pk}")
    Person.objects.create(pk=unlinked.pk, employee_no="OTHER", name="不能按主键匹配")
    UserPersonLink.objects.create(user=user, person=person, created_by=user)
    with django_assert_num_queries(1):
        names = services.user_display_names([user.pk, unlinked.pk, grant_user.pk, 999999])
    assert names == {
        user.pk: "人员主库姓名",
        unlinked.pk: "姓名未维护",
        grant_user.pk: "飞书姓名",
        999999: "姓名未维护",
    }
    assert services.user_display_names([]) == {}


def test_security_names_preserve_visibility_and_system_actor():
    admin = User.objects.create(username="admin", first_name="管理员", is_superuser=True)
    other = User.objects.create(username="other", first_name="其他人员")
    audit_services.record_security_event("login_succeeded", "ok", actor=admin, target_user=other)
    audit_services.record_security_event("login_failed", "ok")
    result = audit_services.security_event_page(admin, page=1)
    assert result["items"][0].actor_name == "系统/未认证"
    assert result["items"][1].actor_name == "管理员"
    assert result["items"][1].target_user_name == "其他人员"
    with pytest.raises(PermissionDenied):
        audit_services.security_event_page(other, page=1)


def test_authorization_records_show_user_names():
    admin = User.objects.create(username="feishu_admin", first_name="管理员", is_superuser=True)
    audit_services.record_business_operation(
        actor=admin,
        action="authorization.changed",
        object_type="authorization",
        object_id=1,
        reason="测试",
        before={},
        after={},
    )
    assert services.authorization_events(admin)["items"][0].actor_name == "管理员"
    assert services.authorization_legacy(admin)["items"][0]["display_name"] == "管理员"


def test_person_link_search_is_limited_to_granted_staff():
    admin = User.objects.create(username="admin", is_superuser=True)
    other = User.objects.create(username="other")
    LoginGrant.objects.create(
        user=other, tenant_key="review-tenant", employee_no="G1", display_name="授权人员"
    )
    person = Person.objects.create(employee_no="G1", name="授权人员")
    Person.objects.create(employee_no="PRIVATE", name="未授权人员")
    result = services.person_link_options(admin, search="人员")
    assert result == {"count": 1, "items": [{"id": person.pk, "label": "授权人员 · G1"}]}
    with pytest.raises(PermissionDenied):
        services.person_link_options(other)


def test_trial_and_project_history_show_names_without_rewriting_snapshots():
    from tests.test_project_trials import _approved_trial, _record_result

    from modules.annotation.models import ProjectInitiationRequest
    from modules.audit.models import BusinessOperation

    pmo, pm, project, trial = _approved_trial()
    application = ProjectInitiationRequest.objects.get(pk=project.initiation.pk)
    snapshot = dict(application.snapshot)
    original_reviews = list(application.details["review_history"])
    result = _record_result(pm, trial)
    assert result.status_code == 200, result.content
    assert result.json()["revisions"][0]["recorded_by_name"] == "审核 PM"
    history = pmo.get(f"/api/v1/annotation-projects/projects/{project.pk}/history")
    assert history.status_code == 200, history.content
    assert history.json()["application"]["actor_name"] == "审核 PM"
    assert history.json()["statuses"][-1]["changed_by_name"] == "审核 PM"
    assert history.json()["operations"][0]["actor_name"]
    reviewed = pm.get(f"/api/v1/annotation-projects/applications/{application.pk}").json()
    assert reviewed["review_history"][0]["reviewer_name"]
    application.refresh_from_db()
    assert application.snapshot == snapshot
    assert application.details["review_history"] == original_reviews
    assert (
        "pm_name"
        not in BusinessOperation.objects.filter(object_type="project", object_id=project.pk)
        .first()
        .after
    )


def test_quotation_and_acceptance_event_names():
    from tests.test_quotations import create, setup_quote

    _, pm, _, _, payload = setup_quote()
    quote = create(pm, payload)
    assert quote["events"][0]["actor_name"] == "审核 PM"
    # Reuse the authorized project's identities for historical acceptance records.
    from modules.annotation import services as annotation_services
    from modules.annotation.models import AcceptanceBatch, AcceptanceEvent

    project_id = quote["project_id"]
    batch = AcceptanceBatch.objects.create(
        project_id=project_id,
        sequence=1,
        title="测试验收",
        amount=1,
        recorded_by_id=pm.session["_auth_user_id"],
    )
    AcceptanceEvent.objects.create(
        batch=batch,
        action="CREATE",
        recorded_by_id=pm.session["_auth_user_id"],
    )
    user = User.objects.get(pk=pm.session["_auth_user_id"])
    result = annotation_services.acceptance_detail(user, batch.pk)
    assert result["recorded_by_name"] == "审核 PM"
    assert result["revisions"][0]["recorded_by_name"] == "审核 PM"


def test_saved_historical_name_has_precedence():
    rows = [{"reviewer_id": 99999, "reviewer_name": "历史姓名"}]
    services.attach_user_names(rows, id_field="reviewer_id", name_field="reviewer_name")
    assert rows[0]["reviewer_name"] == "历史姓名"


def test_employee_number_is_not_used_as_a_name():
    user = User.objects.create(username="feishu_technical")
    LoginGrant.objects.create(
        user=user, employee_no="MC00001", display_name="MC00001", tenant_key="review-tenant"
    )
    assert services.user_display_names([user.pk])[user.pk] == "姓名未维护"


def test_permission_history_projects_person_names_without_changing_audit_data():
    from modules.audit.models import BusinessOperation

    admin = User.objects.create(username="admin", is_superuser=True)
    person = Person.objects.create(employee_no="LATE", name="历史授权人员")
    operation = audit_services.record_business_operation(
        actor=admin,
        action="authorization.changed",
        object_type="authorization",
        object_id=1,
        before={},
        after={"configuration": {"person_id": person.pk}},
        reason="测试",
    )
    result = services.authorization_events(admin)["items"][0]
    assert result.person_names[person.pk] == "历史授权人员"
    assert BusinessOperation.objects.get(pk=operation.pk).after == {
        "configuration": {"person_id": person.pk}
    }


def test_configured_people_beyond_first_page_keep_their_names():
    from django.contrib.auth.models import Group

    from modules.iam.models import AuthorizationBinding, RoleProfile

    admin = User.objects.create(username="admin", is_superuser=True)
    people = Person.objects.bulk_create(
        [Person(employee_no=f"N{i}", name=f"人员{i}") for i in range(101)]
    )
    role = RoleProfile.objects.create(group=Group.objects.create(name="测试角色"))
    AuthorizationBinding.objects.create(
        role=role,
        target_type="person",
        person=people[-1],
        reason="测试",
    )
    state = services.authorization_state(admin)
    assert next(row for row in state["people"] if row["id"] == people[-1].pk)["name"] == "人员100"
