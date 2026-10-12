import httpx
import pytest
from ninja.errors import HttpError

from modules.approval.dispatcher import dispatch_approval
from modules.hr.models import Person, PersonnelChange
from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.feishu.field_mapper import normalize_approval
from modules.integration.models import IntegrationInboxEvent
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
def test_raw_normalize_cannot_infer_employee_from_initiator(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    with pytest.raises(HttpError) as error:
        normalize_approval_instance(
            probation_payload(), fetch_contact=contact_client().fetch_contact
        )
    assert error.value.status_code == 503
    assert not IntegrationInboxEvent.objects.exists()


@pytest.mark.django_db
def test_raw_approved_probation_cannot_convert_without_evidence(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    person = Person.objects.create(employee_no="E-100", name="转正员工", status="PROBATION")
    with pytest.raises(HttpError) as error:
        apply_feishu_approval_instance(
            probation_payload(), fetch_contact=contact_client().fetch_contact
        )
    person.refresh_from_db()
    assert error.value.status_code == 503
    assert person.status == "PROBATION"
    assert not PersonnelChange.objects.exists()


@pytest.mark.django_db
def test_pending_probation_does_not_change_person(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    person = Person.objects.create(employee_no="E-100", name="转正员工", status="PROBATION")
    with pytest.raises(HttpError) as error:
        apply_feishu_approval_instance(
            probation_payload(status="PENDING"), fetch_contact=contact_client().fetch_contact
        )
    person.refresh_from_db()
    assert person.status == "PROBATION"
    assert error.value.status_code == 503


@pytest.mark.django_db
def test_raw_approved_resignation_cannot_resign_without_evidence(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    person = Person.objects.create(employee_no="E-100", name="离职员工", status="ACTIVE")
    with pytest.raises(HttpError) as error:
        apply_feishu_approval_instance(
            resignation_payload(), fetch_contact=contact_client().fetch_contact
        )
    person.refresh_from_db()
    assert error.value.status_code == 503
    assert person.status == "ACTIVE"
    assert not PersonnelChange.objects.exists()


@pytest.mark.django_db
def test_raw_transfer_cannot_infer_employee_or_persist_assignment(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    with pytest.raises(HttpError) as error:
        normalize_approval_instance(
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
    assert error.value.status_code == 503
    assert not IntegrationInboxEvent.objects.exists()
    assert (
        dispatch_approval(
            normalize_approval(
                dict(
                    instance_code="typed-transfer",
                    approval_type="POSITION_TRANSFER",
                    employee_no="E-100",
                    status="APPROVED",
                )
            )
        )
        == "transfer"
    )


@pytest.mark.django_db
def test_unknown_employee_no_does_not_fallback_to_name(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "secret"
    Person.objects.create(employee_no="E-OTHER", name="同名员工", status="PROBATION")
    with pytest.raises(HttpError) as error:
        apply_feishu_approval_instance(
            probation_payload(), fetch_contact=contact_client("E-100").fetch_contact
        )
    assert error.value.status_code == 503
    assert Person.objects.get(employee_no="E-OTHER").status == "PROBATION"
