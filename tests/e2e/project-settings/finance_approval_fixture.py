"""Synthetic finance records, available only inside the runner-owned E2E database."""

import json
import re
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone


def seed(fixtures):
    from modules.hr.models import Person
    from modules.integration.models import (
        FeishuSyncConfig,
        FeishuTenant,
        FinanceApprovalRecord,
    )

    if not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", settings.DATABASES["default"]["NAME"]):
        raise RuntimeError("finance_fixture_requires_owned_database")
    if settings.FEISHU_FINANCE_APP_ID != "cli_synthetic_finance":
        raise RuntimeError("finance_fixture_requires_synthetic_app")
    identities = json.loads(fixtures.read_text(encoding="utf-8"))
    person = Person.objects.get(pk=identities["financial_operator"]["person_id"])
    tenant, _ = FeishuTenant.objects.get_or_create(tenant_key="synthetic-project-tenant")
    config, _ = FeishuSyncConfig.objects.get_or_create(
        app_id=settings.FEISHU_FINANCE_APP_ID,
        tenant=tenant,
        defaults={
            "company_id": person.company_id,
            "read_enabled": True,
            "approval_enabled": True,
        },
    )
    now = timezone.now()
    for kind, definition in settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS.items():
        failed = kind == "EXPENSE_CLAIM"
        FinanceApprovalRecord.objects.create(
            config=config,
            app_id=config.app_id,
            tenant_key=tenant.tenant_key,
            approval_type=kind,
            source_approval_code="SYNTHETIC-STALE-DEFINITION"
            if kind == "PROJECT_PAYMENT"
            else definition,
            source_instance_code=f"SYNTHETIC-{kind}-1",
            conclusion="APPROVED",
            approved_amount=Decimal("128.50"),
            currency="USD" if kind == "CORPORATE_PAYMENT" else "CNY",
            application={
                "reason": "合成审批申请事由",
                "fields": [
                    {
                        "id": "reason",
                        "name": "申请事由",
                        "type": "textarea",
                        "value": "合成审批申请事由",
                    }
                ],
            },
            attachments=[
                {
                    "name": "合成发票资料",
                    "source_reference": "urlsha256-" + "a" * 64
                    if kind == "PROJECT_PAYMENT"
                    else "SYNTHETIC-INVOICE-REF",
                    "source_field_id": "files",
                    "status": "CONTROLLED" if kind == "PROJECT_PAYMENT" else "UNAVAILABLE",
                    "reason": "合成附件权限尚未核验",
                }
            ],
            read_status="FAILED" if failed else "READ",
            read_at=now - timedelta(days=1),
            last_success_at=now - timedelta(days=1),
            last_attempt_at=now,
            failure_reason="合成来源读取失败" if failed else "",
            invoice_number="SYNTHETIC-EXPENSE-INVOICE" if failed else "",
            invoice_confirmed=failed,
        )
