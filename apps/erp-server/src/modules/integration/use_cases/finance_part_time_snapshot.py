"""Immutable approved evidence; callable only from trusted domain services."""

import copy

from django.db import transaction

from ..dto.finance_approval_source import FinanceApprovalSourceError
from ..models import FeishuSyncConfig, FinanceApprovalRecord
from .finance_approval_access import valid_record_source


def source_config_hash():
    from django.conf import settings

    from .finance_approval_reads import _digest

    return _digest(
        {
            "definition": settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS.get("PROJECT_PAYMENT"),
            "mapping": settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS.get("PROJECT_PAYMENT"),
        }
    )


def archive_config_matches(record, config):
    return not record.approved_snapshot or (
        record.approved_config_version == config.version
        and record.approved_config_hash == source_config_hash()
    )


def _restore_archive(record, frozen):
    if frozen:
        record.approved_amount = frozen.get("approved_amount")
    for key in (
        "approved_amount",
        "currency",
        "application",
        "attachments",
        "project_code",
        "project_name",
        "source_applicant_open_id",
        "project_id",
        "project_match",
    ):
        if key in frozen:
            setattr(record, key, copy.deepcopy(frozen[key]))


def _merge_known(old, new):
    """Only JSON null/absent paths are missing; list occurrences never move."""
    if old is None:
        return copy.deepcopy(new), new is not None, False
    if new is None:
        return copy.deepcopy(old), False, False
    if isinstance(old, dict) and isinstance(new, dict):
        # A control/line identity change is not a missing value at the same path.
        if any(
            old.get(key) is not None and new.get(key) is not None and old[key] != new[key]
            for key in ("id", "source_line_no")
        ):
            return copy.deepcopy(old), False, True
        result = copy.deepcopy(old)
        changed = conflict = False
        for key, value in new.items():
            merged, filled, different = _merge_known(old.get(key), value)
            if key not in old:
                filled = True
            result[key] = merged
            changed |= filled
            conflict |= different
        return result, changed, conflict
    if isinstance(old, list) and isinstance(new, list):
        result = copy.deepcopy(old)
        changed = False
        conflict = len(old) != len(new)
        for index in range(min(len(old), len(new))):
            result[index], filled, different = _merge_known(old[index], new[index])
            changed |= filled
            conflict |= different
        return result, changed, conflict
    return copy.deepcopy(old), False, type(old) is not type(new) or old != new


def approved_facts_differ(record, values, snapshot):
    """Read-only twin of freeze_approved_source's part_time_source_discrepancy checks.

    Lets a read that fails earlier (attachment verification) still report that the
    amount, project, applicant or application differs from what was approved.
    """
    frozen = record.approved_snapshot or {}
    if not frozen or values["conclusion"] != "APPROVED":
        return False
    prior = frozen.get("completeness", {})
    old_application = copy.deepcopy(frozen.get("application", {}))
    incoming_application = copy.deepcopy(snapshot["application"])
    for key in ("source_start_time", "source_end_time"):
        old_application.pop(key, None)
        incoming_application.pop(key, None)
    old_requested = old_application.pop("requested_amount", None)
    incoming_requested = incoming_application.pop("requested_amount", None)
    _, _, conflict = _merge_known(old_application, incoming_application)
    if snapshot.get("source_completeness", {}).get("application", True) and not conflict:
        _, _, conflict = _merge_known(old_requested, incoming_requested)
    if conflict:
        return True
    applicant = snapshot.get("source_applicant_open_id", "")
    saved_applicant = frozen.get("source_applicant_open_id")
    if saved_applicant and applicant and saved_applicant != applicant:
        return True
    if values["approved_amount"] is not None and prior.get("amount"):
        # freeze_approved_source fills a missing currency before comparing it.
        currency = frozen.get("currency", snapshot["currency"])
        if frozen.get("approved_amount") != snapshot["approved_amount"]:
            return True
        if currency != snapshot["currency"]:
            return True
    has_project = values["project_code"] or values["application"].get("payment_details")
    return bool(
        has_project
        and prior.get("project")
        and any(frozen.get(key) != snapshot[key] for key in ("project_code", "project_name"))
    )


def freeze_approved_source(record, values, snapshot, *, config):
    # Caller owns settlement/config/record/job locks and a valid read lease.
    from .finance_approval_reads import _digest, _match_project

    frozen = copy.deepcopy(record.approved_snapshot)
    if not archive_config_matches(record, config):
        _restore_archive(record, frozen)
        return "part_time_source_stale"
    diagnostic = ""
    if values["conclusion"] == "APPROVED":
        initial = not frozen
        changed = initial
        if "currency" not in frozen:
            frozen["currency"] = snapshot["currency"]
            changed = True
        prior = {
            "amount": False,
            "project": False,
            "application": False,
            "attachments": False,
            **frozen.get("completeness", {}),
        }
        completeness = snapshot.get("source_completeness", {})
        old_application = copy.deepcopy(frozen.get("application", {}))
        incoming_application = copy.deepcopy(snapshot["application"])
        source_times = {}
        source_times_filled = False
        for key in ("source_start_time", "source_end_time"):
            if old_application.get(key) not in (None, 0):
                source_times[key] = old_application[key]
            elif incoming_application.get(key) not in (None, 0):
                source_times[key] = incoming_application[key]
                source_times_filled = True
            old_application.pop(key, None)
            incoming_application.pop(key, None)
        # requested_amount is an aggregate. It cannot become authoritative from a
        # response contradicting already archived row amounts/reasons/projects.
        old_requested = old_application.pop("requested_amount", None)
        incoming_requested = incoming_application.pop("requested_amount", None)
        had_requested = (
            "requested_amount" in frozen.get("application", {})
            or "requested_amount" in snapshot["application"]
        )
        application, filled, raw_conflict = _merge_known(old_application, incoming_application)
        changed |= filled or source_times_filled
        complete_application = completeness.get("application", True) and not raw_conflict
        application.update(source_times)
        requested = old_requested
        if complete_application:
            requested, filled, aggregate_conflict = _merge_known(old_requested, incoming_requested)
            changed |= filled
            raw_conflict |= aggregate_conflict
        if had_requested:
            application["requested_amount"] = requested
        frozen["application"] = application
        if raw_conflict:
            diagnostic = "part_time_source_discrepancy"
        if complete_application and not raw_conflict and not prior["application"]:
            prior["application"] = True
            changed = True
        applicant = snapshot.get("source_applicant_open_id", "")
        if not frozen.get("source_applicant_open_id"):
            if "source_applicant_open_id" not in frozen or applicant:
                frozen["source_applicant_open_id"] = applicant
                changed = True
        elif applicant and frozen["source_applicant_open_id"] != applicant:
            diagnostic = "part_time_source_discrepancy"
        if values["approved_amount"] is not None:
            if prior["amount"]:
                if (
                    frozen.get("approved_amount") != snapshot["approved_amount"]
                    or frozen.get("currency") != snapshot["currency"]
                ):
                    diagnostic = "part_time_source_discrepancy"
            elif complete_application and not raw_conflict:
                frozen["approved_amount"], frozen["currency"] = (
                    snapshot["approved_amount"],
                    snapshot["currency"],
                )
                prior["amount"] = True
                changed = True
        if values["project_code"] or values["application"].get("payment_details"):
            if prior["project"]:
                if any(
                    frozen.get(key) != snapshot[key] for key in ("project_code", "project_name")
                ):
                    diagnostic = "part_time_source_discrepancy"
            else:
                for key in ("project_code", "project_name"):
                    frozen[key] = snapshot[key]
                frozen["project_id"], frozen["project_match"] = (
                    record.project_id,
                    record.project_match,
                )
                prior["project"] = True
                changed = True
        if completeness.get("attachments", True):
            if prior["attachments"]:
                old = [
                    {
                        key: value
                        for key, value in item.items()
                        if key not in {"occurrence_key", "source_reference"}
                    }
                    for item in frozen["attachments"]
                ]
                current = [
                    {
                        key: value
                        for key, value in item.items()
                        if key not in {"occurrence_key", "source_reference"}
                    }
                    for item in snapshot["attachments"]
                ]
                if old != current:
                    # An amount, project or applicant discrepancy outranks an attachment
                    # change: its message already says the original attachments were kept.
                    if not diagnostic:
                        diagnostic = "part_time_attachment_changed"
                else:
                    for frozen_item, current_item in zip(
                        frozen["attachments"], snapshot["attachments"], strict=True
                    ):
                        if frozen_item.get("source_reference") != current_item.get(
                            "source_reference"
                        ):
                            frozen_item["source_reference"] = current_item["source_reference"]
                            changed = True
            else:
                frozen["attachments"] = copy.deepcopy(snapshot["attachments"])
                for index, item in enumerate(frozen["attachments"], 1):
                    item["occurrence_key"] = f"{record.pk}:attachment:{index}"
                prior["attachments"] = True
                changed = True
        if not frozen.get("project_id") and prior["project"]:
            local, match, _reason = _match_project(
                record,
                {
                    "project_code": frozen.get("project_code", ""),
                    "project_name": frozen.get("project_name", ""),
                    "application": frozen["application"],
                },
            )
            if local is not None:
                frozen["project_id"], frozen["project_match"] = local.pk, match
                changed = True
        if changed:
            record.approved_generation += 1
            frozen["completeness"] = prior
            frozen["digest"] = _digest(
                {key: value for key, value in frozen.items() if key != "digest"}
            )
            record.approved_snapshot = frozen
            record.approved_config_hash = source_config_hash()
            record.approved_config_version = config.version
    _restore_archive(record, frozen)
    if record.approved_generation:
        from modules.annotation.services import queue_part_time_approval_cost

        record_id, generation = record.pk, record.approved_generation
        transaction.on_commit(
            lambda: queue_part_time_approval_cost(record_id, generation=generation), robust=True
        )
    if record.conclusion == "APPROVED" and frozen.get("completeness", {}).get("attachments"):
        from ..services import queue_part_time_attachments

        transaction.on_commit(
            lambda: queue_part_time_attachments(
                record.pk, generation=record.approved_generation, verify_source=True
            ),
            robust=True,
        )
    return diagnostic


def part_time_source_snapshot(record_id, *, generation):
    with transaction.atomic():
        pointer = FinanceApprovalRecord.objects.get(pk=record_id)
        if pointer.config_id is None:
            raise FinanceApprovalSourceError("part_time_source_stale")
        FeishuSyncConfig.objects.select_for_update().get(pk=pointer.config_id)
        record = (
            FinanceApprovalRecord.objects.select_for_update(of=("self",))
            .select_related("config__tenant", "config__company")
            .get(pk=record_id)
        )
        if (
            record.approval_type != "PROJECT_PAYMENT"
            or type(generation) is not int
            or generation != record.approved_generation
            or not generation
            or not record.approved_snapshot
            or not valid_record_source(record, record.config)
            or record.approved_config_version != record.config.version
            or record.approved_config_hash != source_config_hash()
        ):
            raise FinanceApprovalSourceError("part_time_source_stale")
        result = copy.deepcopy(record.approved_snapshot)
        defaults = {
            "approved_amount": None,
            "currency": None,
            "project_code": "",
            "project_name": "",
            "project_id": None,
            "project_match": "UNMATCHED",
            "application": {},
            "attachments": [],
            "completeness": {
                "amount": False,
                "project": False,
                "application": False,
                "attachments": False,
            },
        }
        return {
            **defaults,
            **result,
            "approved_at": result.get("application", {}).get("source_end_time") or None,
            "source_start_time": result.get("application", {}).get("source_start_time"),
            "source_end_time": result.get("application", {}).get("source_end_time"),
            "record_id": record.pk,
            "generation": generation,
            "status": record.conclusion,
            "eligible": record.conclusion == "APPROVED"
            and result.get("completeness", {}).get("amount", False)
            and result.get("project_id") is not None
            and result.get("project_match") == "MATCHED",
            "source": {
                "app_id": record.app_id,
                "tenant_key": record.tenant_key,
                "approval_code": record.source_approval_code,
                "instance_code": record.source_instance_code,
                "config_id": record.config_id,
                "config_version": record.approved_config_version,
            },
        }
