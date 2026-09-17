import httpx
import pytest

from modules.approval.dispatcher import dispatch_approval
from modules.hr.models import Person
from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.feishu.field_mapper import normalize_approval
from modules.integration.services import apply_feishu_approval_instance, normalize_approval_instance

PROBATION_CODE = "0A06E29E-2F0D-4BB0-9C5C-95308D9AAF32"
RESIGNATION_CODE = "852C591F-D3AB-44A3-B5ED-411136B5E9C7"
TRANSFER_CODE = "2CBDD706-C468-40E2-AC88-EB96C08F7DAF"


def transport_for(bodies, requests):
    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=bodies[len(requests) - 1])

    return httpx.MockTransport(handler)


def contact_client(employee_no="E-100"):
    return FeishuContactClient(
        transport_for(
            [
                {"code": 0, "tenant_access_token": "t-test"},
                {
                    "code": 0,
                    "data": {
                        "user": {
                            "user_id": "u-1",
                            "open_id": "ou_1",
                            "union_id": "on_1",
                            "employee_no": employee_no,
                        }
                    },
                },
            ],
            [],
        )
    )


def probation_payload(status="APPROVED"):
    return {
        "instance_code": "inst-prob-1",
        "approval_code": PROBATION_CODE,
        "user_id": "ou_1",
        "form": '[{"id":"widget15995581416830001","value":"2026-09-15"}]',
        "status": status,
    }


def resignation_payload():
    return {
        "instance_code": "inst-res-1",
        "approval_code": RESIGNATION_CODE,
        "user_id": "ou_1",
        "form": '[{"id":"widget16510500562920001","value":"2026-09-30"}]',
        "status": "APPROVED",
    }


@pytest.mark.django_db
def test_normalize_resolves_employee_no_from_contact(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    event = normalize_approval_instance(
        probation_payload(), fetch_contact=contact_client().fetch_contact
    )
    assert event.details["employee_no"] == "E-100"
    assert event.details["employee_identity"] == "ou_1"
    assert event.status == "NORMALIZED"


@pytest.mark.django_db
def test_approved_probation_matches_person_and_converts(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    person = Person.objects.create(employee_no="E-100", name="转正员工", status="PROBATION")
    apply_feishu_approval_instance(
        probation_payload(), fetch_contact=contact_client().fetch_contact
    )
    person.refresh_from_db()
    assert person.status == "ACTIVE"


@pytest.mark.django_db
def test_pending_probation_does_not_change_person(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    person = Person.objects.create(employee_no="E-100", name="转正员工", status="PROBATION")
    apply_feishu_approval_instance(
        probation_payload(status="PENDING"), fetch_contact=contact_client().fetch_contact
    )
    person.refresh_from_db()
    assert person.status == "PROBATION"


@pytest.mark.django_db
def test_approved_resignation_matches_person_and_resigns(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    person = Person.objects.create(employee_no="E-100", name="离职员工", status="ACTIVE")
    apply_feishu_approval_instance(
        resignation_payload(), fetch_contact=contact_client().fetch_contact
    )
    person.refresh_from_db()
    assert person.status == "RESIGNED"


@pytest.mark.django_db
def test_transfer_resolves_employee_no_and_selects_assignment_handler(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    event = normalize_approval_instance(
        {
            "instance_code": "inst-tr-1",
            "approval_code": TRANSFER_CODE,
            "user_id": "ou_1",
            "form": (
                '[{"id":"widget17157433620","value":{"new_department_id":"d-2",'
                '"new_position_id":"p-2","effective_date":"2026-10-01"}}]'
            ),
            "status": "APPROVED",
        },
        fetch_contact=contact_client().fetch_contact,
    )
    assert event.details["employee_no"] == "E-100"
    assert dispatch_approval(normalize_approval(event.details)) == "transfer"


@pytest.mark.django_db
def test_unknown_employee_no_does_not_fallback_to_name(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    Person.objects.create(employee_no="E-OTHER", name="同名员工", status="PROBATION")
    with pytest.raises(Person.DoesNotExist):
        apply_feishu_approval_instance(
            probation_payload(), fetch_contact=contact_client("E-100").fetch_contact
        )
