import pytest

from modules.integration.feishu.identity_preflight import IdentityRecord, validate_snapshot


def check(records, **kwargs):
    return validate_snapshot(app_id="test-app", tenant_key="test-tenant", records=records, **kwargs)


def test_snapshot_fingerprint_is_independent_of_page_order():
    rows = [
        IdentityRecord("test-tenant", "open1", "E1"),
        IdentityRecord("test-tenant", "open2", "E2"),
    ]
    assert check(rows, complete=True) == check(list(reversed(rows)), complete=True)
    assert check(rows, complete=True).count == 2


@pytest.mark.parametrize(
    "rows,complete,error",
    [
        ([], False, "snapshot_incomplete"),
        ([IdentityRecord("other-tenant", "open1", "E1")], True, "tenant_mismatch"),
        ([IdentityRecord("test-tenant", "open1", "")], True, "identity_incomplete"),
        (
            [
                IdentityRecord("test-tenant", "open1", "E1"),
                IdentityRecord("test-tenant", "open2", "E1"),
            ],
            True,
            "identity_duplicate",
        ),
        (
            [
                IdentityRecord("test-tenant", "open1", "E1"),
                IdentityRecord("test-tenant", "open1", "E2"),
            ],
            True,
            "identity_duplicate",
        ),
    ],
)
def test_incomplete_or_ambiguous_snapshot_cannot_be_used(rows, complete, error):
    with pytest.raises(ValueError, match=error):
        check(rows, complete=complete)
