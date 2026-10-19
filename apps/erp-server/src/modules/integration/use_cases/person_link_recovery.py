"""Lease watchdog publication, fenced by owner token and batch version, without Beat."""

from math import ceil

from django.db import transaction
from django.utils import timezone

from ..models import PersonIdentityLinkBatch


def request_recovery(batch, item=None):
    row = item or batch
    if row.lease_token and row.recovery_token != row.lease_token:
        batch_id, item_id, token, version = (
            batch.pk,
            item.pk if item else None,
            row.lease_token,
            batch.version,
        )
        transaction.on_commit(lambda: _publish(batch_id, item_id, token, version))


def _publish(batch_id, item_id, token, version):
    from ..tasks import execute_person_link_batch_task, read_person_link_preview_task
    from .person_link_execution import _finish_batch, _terminal_item
    from .person_link_preview import _fail

    def current():
        batch = PersonIdentityLinkBatch.objects.select_for_update().get(pk=batch_id)
        row = batch.items.select_for_update().get(pk=item_id) if item_id else batch
        eligible = (
            batch.version == version
            and row.lease_token == token
            and row.lease_until
            and row.recovery_token != token
            and (row.execution_status == "RUNNING" if item_id else batch.status == "READING")
        )
        return batch, row, eligible

    with transaction.atomic():
        batch, row, eligible = current()
        if not eligible:
            return
        countdown = max(1, ceil((row.lease_until - timezone.now()).total_seconds()) + 1)
    task = execute_person_link_batch_task if item_id else read_person_link_preview_task
    try:
        task.apply_async(args=[batch_id], countdown=countdown)
    except Exception:
        with transaction.atomic():
            batch, row, eligible = current()
            if eligible:
                if item_id:
                    _terminal_item(batch, row, "ENQUEUE_FAILED")
                    _finish_batch(batch)
                else:
                    _fail(batch, "ENQUEUE_FAILED")
        return
    # Never persist acceptance before the broker accepts. Duplicate publication
    # after a process death is harmless: claims and commits fence owner tokens.
    with transaction.atomic():
        _, row, eligible = current()
        if eligible:
            row.recovery_token = token
            row.save(update_fields=["recovery_token", "updated_at"])
