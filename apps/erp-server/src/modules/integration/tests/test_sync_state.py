"""状态门槛不依赖外部飞书；调用者授权与真正写入另行接入。"""

import importlib.util

import pytest
from ninja.errors import HttpError

from modules.integration.models import IntegrationSyncItem

from . import test_structured_sync_models as model_tests


@pytest.fixture(name="sync")
def sync_resources(db):
    return model_tests.sync.__wrapped__(db)


def validator(name):
    path = "modules.integration.use_cases.sync_state"
    assert importlib.util.find_spec(path) is not None, "缺少结构化状态校验"
    module = __import__(path, fromlist=[name])
    return getattr(module, name)


def item(sync, **kwargs):
    return IntegrationSyncItem.objects.create(
        batch=sync.batch,
        item_key=kwargs.pop("item_key", "person:ou-a"),
        entity_kind="PERSON",
        action="IMPORT",
        **kwargs,
    )


@pytest.mark.parametrize("status", ["PREVIEW", "SUCCEEDED", "ACTIVE", "TYPO"])
def test_batch_cannot_jump_over_reading_and_confirmation(sync, status):
    with pytest.raises(HttpError) as error:
        validator("validate_batch_transition")(sync.batch, status, expected_version=1)
    assert error.value.status_code == 409
    sync.batch.refresh_from_db()
    assert sync.batch.status == "PENDING" and sync.batch.version == 1


def test_state_validator_is_side_effect_free_for_legal_reading(sync):
    validator("validate_batch_transition")(sync.batch, "READING", expected_version=1)
    sync.batch.refresh_from_db()
    assert sync.batch.status == "PENDING" and sync.batch.version == 1


@pytest.mark.parametrize("version", [0, True, 2, "1", None])
def test_batch_rejects_invalid_or_stale_expected_version(sync, version):
    with pytest.raises(HttpError) as error:
        validator("validate_batch_transition")(sync.batch, "READING", expected_version=version)
    assert error.value.status_code == 409


def test_legacy_batch_cannot_enter_structured_state_machine(sync):
    sync.batch.schema_version = 1
    with pytest.raises(HttpError) as error:
        validator("validate_batch_transition")(sync.batch, "READING", expected_version=1)
    assert error.value.status_code == 409


@pytest.mark.parametrize("status", [None, "SKIPPED", "CONFLICT", "PENDING"])
def test_empty_skipped_or_conflicted_preview_is_not_confirmable(sync, status):
    sync.batch.status = "PREVIEW"
    sync.batch.preview_digest = "a" * 64
    if status:
        item(sync, status=status)
    with pytest.raises(HttpError):
        validator("validate_batch_transition")(sync.batch, "CONFIRMED", expected_version=1)


def test_ready_preview_can_be_confirmed_but_not_without_digest(sync):
    sync.batch.status = "PREVIEW"
    item(sync, status="READY")
    with pytest.raises(HttpError):
        validator("validate_batch_transition")(sync.batch, "CONFIRMED", expected_version=1)
    sync.batch.preview_digest = "a" * 64
    validator("validate_batch_transition")(sync.batch, "CONFIRMED", expected_version=1)


@pytest.mark.parametrize("status", [None, "SKIPPED", "READY", "FAILED", "UNKNOWN_RESULT"])
def test_batch_success_requires_a_real_success_and_no_unresolved_items(sync, status):
    sync.batch.status = "RUNNING"
    if status:
        item(sync, status=status)
    with pytest.raises(HttpError):
        validator("validate_batch_transition")(sync.batch, "SUCCEEDED", expected_version=1)


def test_batch_success_accepts_completed_items_and_skipped_items(sync):
    sync.batch.status = "RUNNING"
    item(sync, status="SUCCEEDED")
    item(sync, status="SKIPPED", item_key="person:ou-b")
    validator("validate_batch_transition")(sync.batch, "SUCCEEDED", expected_version=1)


def test_partial_failure_requires_both_success_and_failure(sync):
    sync.batch.status = "RUNNING"
    item(sync, status="FAILED")
    with pytest.raises(HttpError):
        validator("validate_batch_transition")(sync.batch, "PARTIAL_FAILED", expected_version=1)
    item(sync, status="SUCCEEDED", item_key="person:ou-b")
    validator("validate_batch_transition")(sync.batch, "PARTIAL_FAILED", expected_version=1)


@pytest.mark.parametrize(
    "current,target",
    [
        ("PENDING", "SUCCEEDED"),
        ("SUCCEEDED", "READY"),
        ("SKIPPED", "READY"),
        ("UNKNOWN_RESULT", "READY"),
        ("PROCESSING", "TYPO"),
    ],
)
def test_item_rejects_skipping_execution_or_blind_retry(sync, current, target):
    row = item(sync, status=current)
    sync.batch.status = "RUNNING"
    row.batch = sync.batch
    with pytest.raises(HttpError):
        validator("validate_item_transition")(row, target, expected_version=1)


def test_item_retry_requires_processing_batch_and_current_version(sync):
    row = item(sync, status="FAILED")
    with pytest.raises(HttpError):
        validator("validate_item_transition")(row, "READY", expected_version=1)
    row.batch.status = "RUNNING"
    with pytest.raises(HttpError):
        validator("validate_item_transition")(row, "READY", expected_version=2)
    validator("validate_item_transition")(row, "READY", expected_version=1)


def test_unknown_result_must_be_reconciled_not_blindly_retried(sync):
    row = item(sync, status="UNKNOWN_RESULT")
    row.batch.status = "RUNNING"
    validator("validate_item_transition")(row, "SUCCEEDED", expected_version=1)


@pytest.mark.parametrize("batch_status", ["PARTIAL_FAILED", "FAILED"])
def test_unknown_result_can_be_reconciled_after_batch_completion(sync, batch_status):
    row = item(sync, status="UNKNOWN_RESULT")
    row.batch.status = batch_status
    validator("validate_item_transition")(row, "SUCCEEDED", expected_version=1)


@pytest.mark.parametrize("batch_status", ["PARTIAL_FAILED", "FAILED"])
def test_reconciled_batch_can_finish_successfully_without_reexecuting_completed_items(
    sync, batch_status
):
    sync.batch.status = batch_status
    item(sync, status="SUCCEEDED")
    validator("validate_batch_transition")(sync.batch, "SUCCEEDED", expected_version=1)


def test_confirmation_rejects_non_hash_digest_even_if_length_matches(sync):
    sync.batch.status = "PREVIEW"
    sync.batch.preview_digest = "not-a-hash".ljust(64, "!")
    item(sync, status="READY")
    with pytest.raises(HttpError):
        validator("validate_batch_transition")(sync.batch, "CONFIRMED", expected_version=1)
