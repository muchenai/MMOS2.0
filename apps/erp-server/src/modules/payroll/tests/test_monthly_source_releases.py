"""验证内容寻址读口不会因发布件缺失或相互矛盾而伪造一个零金额。"""

import json
from datetime import date
from decimal import Decimal
from hashlib import sha256

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from modules.payroll.use_cases.monthly_salary_inputs import confirmed_source_inputs
from modules.payroll.use_cases.monthly_source_releases import read_publication, source_read_scope

pytestmark = pytest.mark.django_db  # 原生确认来源优先，回退时才读私有发布件。
MONTH = date(2026, 12, 1)


def publish(settings, base=None, *, blob=None, signature=None, version=1):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}}
    base = {
        "state": "CONFIRMED",
        "source": "benefits",
        "source_ref": "R-1",
        "salary_month": "2026-12",
        "version": 1,
        "rows": {"11": {"AJ": "0.00"}, "12": {"AJ": "99.08"}},
        **(base or {}),
    }
    raw = blob if blob is not None else json.dumps(base).encode()
    key = signature or sha256(raw).hexdigest()
    path = f"payroll/upstream-releases/benefits/2026-12/{key}.json"
    default_storage.save(path, ContentFile(raw))
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES = {
        "2026-12": {"benefits": {"source_ref": "R-1", "version": version, "sha256": key}}
    }
    return path


def test_release_returns_only_requested_confirmed_people_and_explicit_zero(settings):
    path = publish(settings)
    with source_read_scope():
        fetched = confirmed_source_inputs(MONTH, [11, 13])
        assert fetched[11].values == {"AJ": Decimal(0)} and fetched[13].values == {}
        default_storage.delete(path)
        assert confirmed_source_inputs(MONTH, [12])[12].values["AJ"] == Decimal("99.08")
    assert read_publication("benefits", month=MONTH, person_ids=[11])["state"] == "UNAVAILABLE"
    assert (
        read_publication("benefits", month=date(2027, 1, 1), person_ids=[11])["state"]
        == "NOT_PUBLISHED"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"signature": "a" * 64},
        {"version": 2},
        {"base": {"salary_month": "2026-11"}},
        {"base": {"state": "PREVIEW"}},
        {"base": {"rows": {"01": {"AJ": "0"}}}},
        {"base": {"rows": {"11": {"BB": "0"}}}},
        {"blob": b'{"state":"CONFIRMED","rows":{},"rows":{}}'},
    ],
)
def test_invalid_source_stays_missing_and_files_never_selected_by_client(settings, changes):
    publish(settings, **changes)
    data = confirmed_source_inputs(MONTH, [11])[11]
    assert not data.values and not data.references and data.issues
