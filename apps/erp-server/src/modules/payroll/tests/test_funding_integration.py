"""真实授权、HTTP、读口和数据库版本边界；合成已固化数据，不伪造飞书终审回执。"""

import base64
from datetime import date
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from django.test import Client
from django.utils import timezone
from openpyxl import load_workbook
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.iam.models import FeishuIdentity
from modules.iam.services import business_permission_dependencies
from modules.payroll import services
from modules.payroll.models import (
    MonthlyPayrollDraft,
    PayrollAttendanceCycle,
    PayrollCalculation,
    PayrollCloseRow,
    PayrollCloseVersion,
    PayrollEntity,
    PayrollPersonProfile,
    PayrollProfileVersion,
)
from modules.payroll.use_cases.funding_totals import ATTACH, EXPORT, GENERATE, VIEW

pytestmark = pytest.mark.django_db


def permissions(p, *codes):
    for code in {dep for c in codes for dep in (c, *business_permission_dependencies(c))}:
        grant_operation(p, code)


def http_client(actor):
    c = Client()
    c.force_login(actor)
    session = c.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return c


def test_real_snapshots_granular_http_and_reopened_prior(settings, monkeypatch):
    from modules.integration import services as integration

    monkeypatch.setattr(
        integration, "send_hr_user_notice", lambda *args, **kwargs: pytest.fail("禁止真实发送")
    )
    activate_granular_permissions()
    actor, p = create_ready_actor(settings, suffix="funding-integrated")
    attach_company_fixture(p)
    prior, month = date(2026, 12, 1), date(2027, 1, 1)
    entity = PayrollEntity.objects.create(code="FUND-I-A", name="合成发薪甲")
    other = PayrollEntity.objects.create(code="FUND-I-B", name="合成发薪乙")
    profile = PayrollPersonProfile.objects.create(
        person=p, payroll_entity=entity, salary_line="PROJECT"
    )
    PayrollProfileVersion.objects.create(
        profile=profile,
        payroll_entity=entity,
        version_no=1,
        change_type="INITIAL",
        effective_from=prior,
        salary_line="PROJECT",
        p_amount="2000",
    )

    def allocation(who, gross, tax):
        cols = {
            "AU": str(gross),
            "AS": "0",
            "BA": str(tax),
            "BB": str(gross - tax),
            "AV": str(tax),
            "AW": "0",
            "AX": "0",
            "AY": "0",
            "AZ": "0",
        }
        return {"entity_id": who.pk, "entity_name": who.name, "columns": cols}

    bank = [allocation(entity, 700, 10), allocation(other, 300, 5)]
    row = {
        **allocation(entity, 1000, 15),
        "person_id": p.pk,
        "employee_no": p.employee_no,
        "entity_id": None,
        "entity_name": "分主体",
        "settlement_allocations": {"BANK": bank},
    }
    cycle = PayrollAttendanceCycle.objects.create(
        month=prior, status="SEALED", sealed_at=timezone.now()
    )
    draft = MonthlyPayrollDraft.objects.create(cycle=cycle, state="CALCULATED")
    calc = PayrollCalculation.objects.create(
        draft=draft,
        version=1,
        revision=draft.revision,
        digest="f" * 64,
        snapshot={"rows": [row], "totals": {"AU": "1000", "AS": "0", "BA": "15", "BB": "985"}},
        actor=actor,
    )
    c = http_client(actor)
    root = "/api/v1/payroll/funding"
    assert c.get(f"{root}/estimates", {"month": "2027-01"}).status_code == 403
    assert (
        c.post(
            f"{root}/approval-attachment", {"month": "2026-12"}, content_type="application/json"
        ).status_code
        == 403
    )
    permissions(p, VIEW, GENERATE, ATTACH)
    response = c.post(
        f"{root}/approval-attachment", {"month": "2026-12"}, content_type="application/json"
    )
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    body = response.json()
    assert body["digest"] == calc.digest
    book = load_workbook(BytesIO(base64.b64decode(body["content_base64"])))
    mapped = {r[0]: r[-1] for r in list(book["分主体汇总"].values)[1:]}
    assert mapped == {"全公司": 985, entity.name: 690, other.name: 295}
    close = PayrollCloseVersion.objects.create(
        draft=draft,
        calculation=calc,
        month=prior,
        version=1,
        digest=calc.digest,
        approval_ref="synthetic-only",
        approval_evidence={},
        totals=calc.snapshot["totals"],
        locked_by=actor,
    )
    PayrollCloseRow.objects.create(
        close=close,
        person=p,
        snapshot=row,
        identity_ciphertext="not-read-for-forecast",
        key_version="test",
    )
    draft.state = "LOCKED"
    draft.save(update_fields=["state"])
    assert (
        c.post(
            f"{root}/approval-attachment", {"month": "2026-12"}, content_type="application/json"
        ).status_code
        == 409
    )
    res = c.post(
        f"{root}/estimates",
        {"month": "2027-01", "idempotency_key": str(uuid4())},
        content_type="application/json",
    )
    assert res.status_code == 200
    sid = res.json()["id"]
    detail = c.get(f"{root}/estimates/{sid}").json()
    assert detail["previous_version"] == 1
    g = next(r for r in detail["groups"] if r["entity_id"] == entity.pk)
    assert (g["withheld"], g["prior_net"]) == ("15.00", "690.00")
    assert c.post(f"{root}/estimates/{sid}/export").status_code == 403
    # 同一账户只在显式获授独立导出权限后才可导出。
    grant_operation(p, EXPORT)
    assert c.post(f"{root}/estimates/{sid}/export").status_code == 200
    draft.state = "CALCULATED"
    draft.save(update_fields=["state"])
    after = services.funding.generate(actor, month=month, idempotency_key=uuid4())
    company = services.funding.detail(actor, estimate_id=after["id"])["groups"][0]
    assert company["prior_net"] is None and company["withheld"] is None
    assert Decimal(g["components"]["AV"]) == 15
