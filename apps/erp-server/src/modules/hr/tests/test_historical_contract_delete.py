import pytest
from django.core.exceptions import PermissionDenied
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr import services
from modules.hr.models import EmploymentContract

pytestmark = pytest.mark.django_db


def test_historical_contract_can_be_deleted_hidden_and_restored(settings):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="historical-delete")
    grant_operation(person, "hr.view_people")
    grant_operation(person, "hr.view_employmentcontract")
    grant_operation(person, "hr.change_employmentcontract")
    contract = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "employee_no": person.employee_no,
            "contract_type": "劳动合同",
        }
    )

    assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 1
    services.set_historical_contract_deleted(
        actor, contract.pk, deleted=True, reason="重复补录，保留正确合同"
    )
    assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 0
    deleted = services.list_historical_contracts(actor, search="", offset=0, include_deleted=True)
    assert deleted["items"][0]["deleted"]
    assert deleted["items"][0]["can_restore"]

    services.set_historical_contract_deleted(
        actor, contract.pk, deleted=False, reason="已核对来源，恢复正确合同"
    )
    assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 1
    history = services.list_historical_contract_changes(actor, contract.pk, offset=0)
    assert history["count"] == 2
    assert history["items"][0]["changes"] == [
        {"field": "status", "before": "DELETED", "after": "ACTIVE"}
    ]
    assert history["items"][1]["changes"] == [
        {"field": "status", "before": "ACTIVE", "after": "DELETED"}
    ]

    grant_operation(person, "hr.change_employmentcontract", effect="deny")
    with pytest.raises(PermissionDenied):
        services.set_historical_contract_deleted(actor, contract.pk, deleted=True, reason="无权")
