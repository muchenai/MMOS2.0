from io import BytesIO
from zipfile import ZipFile

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr import services
from modules.hr.models import EmploymentContract

pytestmark = pytest.mark.django_db


def test_historical_contract_export_includes_manifest_and_original(settings):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="historical-export")
    grant_operation(person, "hr.view_people")
    grant_operation(person, "hr.view_employmentcontract")
    grant_operation(person, "hr.view_employmentcontract_original")
    grant_operation(person, "hr.export_employmentcontracts")
    contract = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "employee_no": person.employee_no,
            "contract_type": "劳动合同",
            "contract_number": "H-EXPORT",
        }
    )
    path = f"hr/direct-contracts/{contract.pk}/{'a' * 64}.pdf"
    default_storage.save(path, ContentFile(b"pdf-content"))
    contract.details = {**contract.details, "pdf_path": path}
    contract.save(update_fields=["details"])

    response = services.export_historical_contracts(actor, [contract.pk])
    archive = b"".join(response.streaming_content)
    with ZipFile(BytesIO(archive)) as zipped:
        assert zipped.read(f"contract-{contract.pk}.pdf") == b"pdf-content"
        manifest = zipped.read("manifest.json").decode("utf-8")
        assert '"issue": null' in manifest

    grant_operation(person, "hr.export_employmentcontracts", effect="deny")
    with pytest.raises(PermissionDenied):
        services.export_historical_contracts(actor, [contract.pk])


def test_historical_contract_export_allows_multiple_contracts_for_one_person(settings):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="historical-export-many")
    for operation in (
        "hr.view_people",
        "hr.view_employmentcontract",
        "hr.view_employmentcontract_original",
        "hr.export_employmentcontracts",
    ):
        grant_operation(person, operation)
    contracts = []
    for index, has_file in enumerate((True, True, False), start=1):
        contract = EmploymentContract.objects.create(
            details={
                "source": "hr_historical_material",
                "person_id": person.pk,
                "employee_no": person.employee_no,
                "contract_number": f"H-MANY-{index}",
            }
        )
        if has_file:
            path = f"hr/direct-contracts/{contract.pk}/{'b' * 64}.pdf"
            default_storage.save(path, ContentFile(f"pdf-{index}".encode()))
            contract.details = {**contract.details, "pdf_path": path}
            contract.save(update_fields=["details"])
        contracts.append(contract)

    response = services.export_historical_contracts(actor, [contract.pk for contract in contracts])
    with ZipFile(BytesIO(b"".join(response.streaming_content))) as archive:
        assert archive.read(f"contract-{contracts[0].pk}.pdf") == b"pdf-1"
        assert archive.read(f"contract-{contracts[1].pk}.pdf") == b"pdf-2"
        manifest = archive.read("manifest.json").decode("utf-8")
        assert "H-MANY-3" in manifest
        assert "未归档原件" in manifest
