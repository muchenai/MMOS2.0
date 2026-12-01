from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from modules.hr.models import Person
from modules.integration import services
from modules.integration.models import DecemberCostImportBatch
from modules.payroll.services import december_cost_labels, december_cost_rates

pytestmark = pytest.mark.django_db
MONTH = date(2026, 12, 1)
BEFORE = datetime(2026, 12, 6, 23, 59, tzinfo=ZoneInfo("Asia/Shanghai"))
AFTER = datetime(2026, 12, 7, tzinfo=ZoneInfo("Asia/Shanghai"))
SOURCE = {"tenant_key": "tenant1", "app_id": "hr1"}


def person_row(key, no, label):
    return dict(record_id=key, employee_no=no, label=label, delivery_line="职能", open_id="")


def test_default_is_read_only_and_people_replay_only_the_frozen_source():
    person = Person.objects.create(name="开发样例", employee_no="MCE00001234")
    rows = [
        person_row("rec1", person.employee_no, "L0"),
        person_row("rec2", "MCE00009999", "L1"),
        person_row("rec3", "", ""),
    ]
    with (
        patch(
            "modules.integration.use_cases.december_cost_import.read_cost_source",
            return_value=(SOURCE, rows),
        ) as reader,
        patch(
            "modules.integration.use_cases.december_cost_import.timezone.now", return_value=BEFORE
        ),
    ):
        preview = services.capture_december_cost_source("people", persist=False)
        assert preview["valid"] == 1
        assert preview["issues"] == 2
        assert not DecemberCostImportBatch.objects.exists()
        batch_id = services.capture_december_cost_source("people", persist=True)["batch_id"]
        assert reader.call_count == 2
    with (
        patch(
            "modules.integration.use_cases.december_cost_import.read_cost_source",
            side_effect=AssertionError("must not reread Feishu"),
        ),
        patch(
            "modules.integration.use_cases.december_cost_import.timezone.now", return_value=AFTER
        ),
    ):
        with pytest.raises(CommandError, match="capture_window_closed"):
            call_command("import_december_cost_labels", "--source", "people", "--capture")
        services.apply_december_cost_batch(batch_id)
        services.apply_december_cost_batch(batch_id)
    from modules.hr.services import monthly_cost_labels

    assert monthly_cost_labels([person.pk], MONTH)[person.pk]["label"] == "L0"
    assert {item["code"] for item in services.december_cost_batch_issues(batch_id)} == {
        "employee_unmatched",
        "employee_identity_missing",
    }


def test_complete_rate_publication_and_failed_batch_retains_last_success():
    from modules.payroll.models import MonthlyCostLabelRate

    standards = MonthlyCostLabelRate.objects.filter(month=MONTH)
    limits = dict(
        (label, (lower, upper))
        for label, lower, upper in standards.values_list(
            "label", "reference_salary_lower", "reference_salary_upper"
        )
    )
    assert limits["L7"] == (16201, 22500)
    assert all(limits[label] == (None, None) for label in set(limits) - {f"L{i}" for i in range(9)})
    original = december_cost_rates()
    assert len(original) == len(december_cost_labels()) == 16
    assert original["L8"] == Decimal("1407.15")
    rows = [
        {"record_id": f"rec{i}", "label": label, "rate": str(value)}
        for i, (label, value) in enumerate(original.items())
    ]
    next(row for row in rows if row["label"] == "L7")["rate"] = " 1,123.45 "
    with patch(
        "modules.integration.use_cases.december_cost_import.read_cost_source",
        return_value=(SOURCE, rows),
    ):
        good = services.capture_december_cost_source("rates", persist=True)["batch_id"]
    with patch("modules.annotation.services.invalidate_person_cost_labels") as invalidate:
        services.apply_december_cost_batch(good)
        assert december_cost_rates()["L7"] == Decimal("1123.45")
        invalidate.assert_called_once_with(None, MONTH)
        assert standards.values_list("reference_salary_lower", "reference_salary_upper").get(
            label="L7"
        ) == (16201, 22500)
        services.apply_december_cost_batch(good)
        assert invalidate.call_count == 1
    rows[0]["rate"] = "1,1.23"
    with patch(
        "modules.integration.use_cases.december_cost_import.read_cost_source",
        return_value=(SOURCE, rows),
    ):
        bad = services.capture_december_cost_source("rates", persist=True)["batch_id"]
    with pytest.raises(ValueError, match="invalid_rate_batch"):
        services.apply_december_cost_batch(bad)
    assert services.december_cost_batch_issues(bad)
    assert december_cost_rates()["L7"] == Decimal("1123.45")


def test_projected_feishu_formula_and_auto_number_do_not_read_salary_inputs():
    from modules.integration.feishu.december_cost_reader import project_cost_row

    assert project_cost_row(
        "rec1",
        {
            "employee_no": 1234,
            "open_id": [{"id": "ou_1234"}],
            "label": {"type": 1, "value": [{"type": "text", "text": "L3"}]},
            "delivery_line": "方言交付线",
        },
        "people",
    ) == {
        "record_id": "rec1",
        "employee_no": "MCE00001234",
        "open_id": "ou_1234",
        "label": "L3",
        "delivery_line": "方言交付线",
    }
    with pytest.raises(ValueError, match="field_value_invalid"):
        project_cost_row(
            "rec1",
            {
                "employee_no": "MCE00001234",
                "open_id": [],
                "label": {"type": 2, "value": [0]},
                "delivery_line": "职能",
            },
            "people",
        )


def test_stale_duplicate_and_unknown_people_rows_are_isolated():
    from modules.hr.models import PersonMonthlyCostLabel

    people = [Person.objects.create(name="样例", employee_no=f"MCE{i:08}") for i in range(4)]
    PersonMonthlyCostLabel.objects.create(
        person=people[3],
        month=MONTH,
        source_record_id="recBound",
        source_label="L6",
        manual_label="L8",
        version=1,
    )
    old = [person_row("rec0", people[0].employee_no, "L0")]
    mixed = [
        person_row("rec0", people[0].employee_no, "L3"),
        person_row("rec1", people[1].employee_no, "L1"),
        person_row("rec2", people[1].employee_no, "L2"),
        person_row("rec3", people[2].employee_no, "过期标签"),
        person_row("rec4", people[3].employee_no, "L4"),
    ]
    with (
        patch(
            "modules.integration.use_cases.december_cost_import.timezone.now", return_value=BEFORE
        ),
        patch(
            "modules.integration.use_cases.december_cost_import.read_cost_source",
            side_effect=[(SOURCE, old), (SOURCE, mixed)],
        ),
    ):
        stale = services.capture_december_cost_source("people", persist=True)["batch_id"]
        good = services.capture_december_cost_source("people", persist=True)["batch_id"]
    result = services.apply_december_cost_batch(good)
    assert (result["applied"], result["issues"]) == (1, 4)
    with pytest.raises(ValueError, match="stale_cost_batch"):
        services.apply_december_cost_batch(stale)
    assert set(
        PersonMonthlyCostLabel.objects.filter(month=MONTH).values_list("source_label", flat=True)
    ) == {"L3", "L6"}
    assert {entry["code"] for entry in services.december_cost_batch_issues(good)} == {
        "employee_ambiguous",
        "unknown_label",
        "employee_identity_conflict",
    }


def test_failed_full_read_is_retained_and_cannot_be_replayed():
    with (
        patch(
            "modules.integration.use_cases.december_cost_import.read_cost_source",
            side_effect=ValueError("contract_pagination_invalid"),
        ),
        pytest.raises(ValueError, match="pagination_invalid"),
    ):
        services.capture_december_cost_source("rates", persist=True)
    failed = DecemberCostImportBatch.objects.get()
    assert failed.state == "READ_FAILED"
    assert services.december_cost_batch_issues(failed.pk) == [
        {"code": "contract_pagination_invalid", "record_id": ""},
    ]
    with pytest.raises(ValueError, match="no_frozen_source"):
        services.apply_december_cost_batch(failed.pk)
    assert december_cost_rates()["L3"] == Decimal("517.50")


def test_capture_ending_at_the_cutover_retains_no_person_inputs():
    rows = [person_row("rec0", "MCE00001234", "L0")]
    with (
        patch(
            "modules.integration.use_cases.december_cost_import.read_cost_source",
            return_value=(SOURCE, rows),
        ),
        patch(
            "modules.integration.use_cases.december_cost_import.timezone.now",
            side_effect=[BEFORE, AFTER, AFTER],
        ),
        pytest.raises(ValueError, match="capture_window_closed"),
    ):
        services.capture_december_cost_source("people", persist=True)
    assert DecemberCostImportBatch.objects.get().snapshot == []


def test_rate_reader_requests_only_selected_view_and_text_fields(settings):
    import json

    import httpx

    from modules.integration.feishu.december_cost_reader import (
        PEOPLE_TABLE,
        PEOPLE_VIEW,
        RATE_TABLE,
        RATE_VIEW,
        read_cost_source,
    )
    from modules.integration.tests.test_personnel_source_preflight import SOURCE as PERSON_CONFIG

    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    settings.FEISHU_PERSONNEL_SOURCE = {
        **PERSON_CONFIG,
        "table_id": PEOPLE_TABLE,
        "view_id": PEOPLE_VIEW,
    }

    def respond(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        if request.url.path.endswith("/tenant/query"):
            data = {"tenant": {"tenant_key": "tenant"}}
        elif request.url.path.endswith(f"{RATE_TABLE}/fields"):
            assert request.method == "GET"
            assert request.url.params["view_id"] == RATE_VIEW
            data = {
                "has_more": False,
                "items": [
                    {"field_name": "成本级别", "field_id": "fldqIPAzOe", "type": 1},
                    {"field_name": "12月岗位成本", "field_id": "fldkleyI0Q", "type": 1},
                    {"field_name": "其他列", "field_id": "fldunused", "type": 1},
                ],
            }
        else:
            assert request.method == "POST" and request.url.path.endswith(
                f"{RATE_TABLE}/records/search"
            )
            assert json.loads(request.content) == {
                "field_names": ["成本级别", "12月岗位成本"],
                "view_id": RATE_VIEW,
            }
            data = {
                "has_more": False,
                "items": [
                    {
                        "record_id": "recr",
                        "fields": {
                            "成本级别": [{"type": "text", "text": "L7"}],
                            "12月岗位成本": " 1,043.93 ",
                        },
                    }
                ],
            }
        return httpx.Response(200, json={"code": 0, "data": data})

    identity, rows = read_cost_source("rates", transport=httpx.MockTransport(respond))
    assert identity["app_id"] == "sample-hr" and identity["tenant_key"] == "tenant"
    assert rows == [{"record_id": "recr", "label": "L7", "rate": "1,043.93"}]


def test_seed_reverse_and_forward_preserve_published_rates():
    from importlib import import_module
    from types import SimpleNamespace

    from django.apps import apps
    from django.db import connection

    from modules.payroll.models import MonthlyCostLabelRate

    migration = import_module("modules.payroll.migrations.0014_seed_december_cost_rates")
    editor = SimpleNamespace(connection=connection)
    updated = MonthlyCostLabelRate.objects.get(month=MONTH, label="L3")
    updated.source_record_id, updated.daily_rate = "rec3", Decimal("517.51")
    updated.save()
    migration.unseed_december_rates(apps, editor)
    migration.seed_december_rates(apps, editor)
    assert len(december_cost_rates()) == 16
    assert december_cost_rates()["L3"] == Decimal("517.51")


def test_people_batch_only_invalidates_changed_people_once():
    first, second = [
        Person.objects.create(name="员工", employee_no=f"MCE{number:08}") for number in (21, 22)
    ]
    rows = [
        person_row("rec21", first.employee_no, "L0"),
        person_row("rec22", second.employee_no, "L1"),
        person_row("rec23", "MCE99999999", "L1"),
    ]
    with (
        patch(
            "modules.integration.use_cases.december_cost_import.read_cost_source",
            return_value=(SOURCE, rows),
        ),
        patch(
            "modules.integration.use_cases.december_cost_import.timezone.now", return_value=BEFORE
        ),
    ):
        batch = services.capture_december_cost_source("people", persist=True)["batch_id"]
    from modules.annotation.services import invalidate_person_cost_labels

    with patch(
        "modules.annotation.services.invalidate_person_cost_labels",
        wraps=invalidate_person_cost_labels,
    ) as invalidate:
        result = services.apply_december_cost_batch(batch)
        assert result == {"batch_id": batch, "applied": 2, "issues": 1}
        assert invalidate.call_count == 1
        changed, month = invalidate.call_args.args
        assert set(changed) == {first.pk, second.pk} and month == MONTH
        services.apply_december_cost_batch(batch)
        assert invalidate.call_count == 1
