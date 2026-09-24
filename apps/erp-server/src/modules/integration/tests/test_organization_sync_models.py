import pytest
from django.db import IntegrityError, transaction

from modules.integration import models


@pytest.mark.django_db
def test_external_mapping_is_one_to_one_per_app_tenant_and_kind():
    models.OrganizationExternalMap.objects.create(
        app_id="app-1",
        tenant_key="tenant-1",
        kind="DEPARTMENT",
        external_id="od-1",
        internal_id=11,
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        models.OrganizationExternalMap.objects.create(
            app_id="app-1",
            tenant_key="tenant-1",
            kind="DEPARTMENT",
            external_id="od-1",
            internal_id=12,
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        models.OrganizationExternalMap.objects.create(
            app_id="app-1",
            tenant_key="tenant-1",
            kind="DEPARTMENT",
            external_id="od-2",
            internal_id=11,
        )

    assert models.OrganizationExternalMap.objects.create(
        app_id="app-1",
        tenant_key="tenant-2",
        kind="DEPARTMENT",
        external_id="od-1",
        internal_id=11,
    ).pk


@pytest.mark.django_db
def test_sync_item_cannot_be_queued_twice_in_one_batch():
    batch = models.OrganizationSyncBatch.objects.create(
        app_id="app-1", tenant_key="tenant-1", direction="PUSH", status="PREVIEWED"
    )
    models.OrganizationSyncItem.objects.create(
        batch=batch, kind="DEPARTMENT", internal_id=11, status="PENDING"
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        models.OrganizationSyncItem.objects.create(
            batch=batch, kind="DEPARTMENT", internal_id=11, status="PENDING"
        )


@pytest.mark.django_db
def test_one_feishu_title_can_map_to_positions_in_two_companies():
    first = models.OrganizationExternalMap.objects.create(
        app_id="app-1",
        tenant_key="tenant-1",
        kind="POSITION",
        external_id="jt-1",
        company_id=101,
        internal_id=201,
    )
    second = models.OrganizationExternalMap.objects.create(
        app_id="app-1",
        tenant_key="tenant-1",
        kind="POSITION",
        external_id="jt-1",
        company_id=102,
        internal_id=202,
    )

    assert first.pk != second.pk
