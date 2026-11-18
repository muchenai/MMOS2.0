import pytest
from cryptography.fernet import Fernet


@pytest.fixture
def identity_keys(settings):
    settings.PART_TIME_IDENTITY_ENCRYPTION_KEYS = {"test-v1": Fernet.generate_key().decode()}
    settings.PART_TIME_IDENTITY_ACTIVE_KEY = "test-v1"
    settings.PART_TIME_IDENTITY_LOOKUP_KEY = "synthetic-test-lookup-key-0000000000"


def test_identity_requires_config_and_encrypted_value_is_recoverable(settings, identity_keys):
    from modules.annotation.use_cases.part_time_settlement_identity import (
        protect_identity,
        reveal_identity,
    )

    protected = protect_identity("000000000000000000")
    assert "000000000000000000" not in protected[0]
    assert reveal_identity(protected[0], protected[1]) == "000000000000000000"
    settings.PART_TIME_IDENTITY_ENCRYPTION_KEYS = {}
    with pytest.raises(ValueError, match="identity_keys_unavailable"):
        protect_identity("000000000000000000")


def test_encryption_rotation_keeps_old_ciphertext_and_stable_lookup(settings, identity_keys):
    from modules.annotation.use_cases.part_time_settlement_identity import (
        protect_identity,
        reveal_identity,
    )

    original = protect_identity("000000000000000000")
    settings.PART_TIME_IDENTITY_ENCRYPTION_KEYS = {
        **settings.PART_TIME_IDENTITY_ENCRYPTION_KEYS,
        "test-v2": Fernet.generate_key().decode(),
    }
    settings.PART_TIME_IDENTITY_ACTIVE_KEY = "test-v2"
    rotated = protect_identity("000000000000000000")
    assert original[2] == rotated[2]
    assert rotated[1] == "test-v2"
    assert reveal_identity(original[0], original[1]) == "000000000000000000"


@pytest.mark.django_db
def test_exact_reuse_and_complete_scan_fill_only_empty_subject(identity_keys):
    from modules.annotation.models import ExternalWorkSubject, PartTimeIdentity
    from modules.annotation.services import create_external_subject
    from modules.annotation.use_cases.part_time_settlement_identity import resolve_identity

    subject = create_external_subject("合成")
    original = subject.subject_code
    assert resolve_identity("合成", "000000000000000000", complete=False, ambiguous=False) is None
    assert PartTimeIdentity.objects.count() == 0
    matched = resolve_identity("合成", "000000000000000000", complete=True, ambiguous=False)
    assert matched.pk == subject.pk
    assert (
        resolve_identity("别名", "000000000000000000", complete=False, ambiguous=False).pk
        == subject.pk
    )
    assert resolve_identity("合成", "111111111111111111", complete=True, ambiguous=False) is None
    subject.refresh_from_db()
    assert subject.subject_code == original
    assert subject.identity_status == ExternalWorkSubject.IdentityStatus.UNVERIFIED


@pytest.mark.django_db
def test_multiple_names_or_identities_stay_pending(identity_keys):
    from modules.annotation.services import create_external_subject
    from modules.annotation.use_cases.part_time_settlement_identity import resolve_identity

    create_external_subject("重名")
    create_external_subject("重名")
    assert resolve_identity("重名", "000000000000000000", complete=True, ambiguous=False) is None
    assert resolve_identity("新名", "111111111111111111", complete=True, ambiguous=True) is None


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("same_identity", [True, False])
def test_concurrent_identity_creation_and_blank_fill_are_unique(identity_keys, same_identity):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    from modules.annotation.models import ExternalWorkSubject, PartTimeIdentity
    from modules.annotation.services import create_external_subject
    from modules.annotation.use_cases.part_time_settlement_identity import resolve_identity

    if not same_identity:
        create_external_subject("并发合成")
    barrier = Barrier(2)

    def run(number):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            target = resolve_identity(
                "并发合成",
                "000000000000000000" if same_identity or number == 0 else "111111111111111111",
                complete=True,
                ambiguous=False,
            )
            return target.pk if target else None
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(run, [0, 1]))
    assert PartTimeIdentity.objects.count() == 1
    assert ExternalWorkSubject.objects.count() == 1
    assert len(set(results)) == (1 if same_identity else 2)
