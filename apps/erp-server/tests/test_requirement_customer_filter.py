import pytest
from tests.test_requirement_intake import _actor

from modules.annotation.models import Customer, ProjectRequirement
from modules.hr.models import Person
from modules.iam.models import UserPersonLink

pytestmark = pytest.mark.django_db
LIST = "/api/v1/annotation-projects/requirements"
OPTIONS = "/api/v1/annotation-projects/requirements/customer-options"


@pytest.fixture(autouse=True)
def auth_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "intake-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["intake-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_customer_filter_applies_before_count_and_pagination():
    client = _actor("FILTER-PMO", admin=True)
    a = Customer.objects.create(customer_code="A", customer_name="甲")
    b = Customer.objects.create(customer_code="B", customer_name="乙")
    for index in range(23):
        ProjectRequirement.objects.create(
            name=f"语音-{index}", customer=a, status="AVAILABLE", is_legacy=False
        )
    ProjectRequirement.objects.create(name="语音-其他", customer=b, is_legacy=False)
    ProjectRequirement.objects.create(name="未关联", is_legacy=False)
    response = client.get(
        LIST,
        {
            "customer_id": a.pk,
            "status": "AVAILABLE",
            "search": "语音",
            "offset": 20,
            "limit": 20,
        },
    )
    assert response.status_code == 200
    assert response.json()["count"] == 23
    assert len(response.json()["items"]) == 3
    assert {row["customer_id"] for row in response.json()["items"]} == {a.pk}
    assert client.get(LIST, {"customer_id": b.pk, "status": "AVAILABLE"}).json()["count"] == 0
    assert client.get(LIST).json()["count"] == 25
    assert client.get(LIST, {"customer_id": 0}).status_code == 422


def test_customer_options_use_requirement_visibility_include_inactive_and_search_code():
    pm = _actor("FILTER-PM", permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no="FILTER-PM", name="PM")
    UserPersonLink.objects.create(
        user_id=pm.session["_auth_user_id"],
        person=person,
        created_by_id=pm.session["_auth_user_id"],
    )
    visible = Customer.objects.create(
        customer_code="KH-OLD", customer_name="历史客户", status="INACTIVE"
    )
    hidden = Customer.objects.create(customer_code="KH-HIDDEN", customer_name="隐藏客户")
    Customer.objects.create(customer_code="UNUSED", customer_name="未使用客户")
    for index in range(23):
        ProjectRequirement.objects.create(
            name=f"可见-{index}", customer=visible, status="AVAILABLE", is_legacy=False
        )
    ProjectRequirement.objects.create(
        name="不可见", customer=hidden, status="DRAFT", is_legacy=False
    )
    response = pm.get(OPTIONS)
    assert response.status_code == 200, response.content
    assert response.json() == {
        "count": 1,
        "items": [{"id": visible.pk, "label": "历史客户 · KH-OLD"}],
    }
    assert pm.get(OPTIONS, {"search": "KH-OLD"}).json()["count"] == 1
    assert pm.get(OPTIONS, {"search": "历史"}).json()["count"] == 1
    assert pm.get(OPTIONS, {"offset": 1}).json()["items"] == []
    assert pm.get(OPTIONS, {"customer_id": hidden.pk}).json()["items"] == []
    assert pm.get(LIST, {"customer_id": hidden.pk}).json()["count"] == 0
    assert _actor("FILTER-NONE").get(OPTIONS).status_code == 403


def test_granular_viewer_can_filter_without_customer_management(settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )
    from tests.test_requirement_unpublish import authenticated_client

    activate_granular_permissions()
    user, person = create_ready_actor(settings, suffix="customer-filter-granular")
    grant_operation(person, "annotation.view_available_requirements")
    client = authenticated_client(user)
    customer = Customer.objects.create(customer_code="GRANULAR", customer_name="细粒度客户")
    visible = ProjectRequirement.objects.create(
        name="可承接", customer=customer, status="AVAILABLE", is_legacy=False
    )
    ProjectRequirement.objects.create(
        name="草稿", customer=customer, status="DRAFT", is_legacy=False
    )
    assert client.get(OPTIONS).json()["items"] == [
        {"id": customer.pk, "label": "细粒度客户 · GRANULAR"}
    ]
    listing = client.get(LIST, {"customer_id": customer.pk}).json()
    assert [row["id"] for row in listing["items"]] == [visible.pk]
    user.is_active = False
    user.save(update_fields=["is_active"])
    assert client.get(OPTIONS).status_code == 401
