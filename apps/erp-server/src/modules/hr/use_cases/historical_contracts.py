"""Authorized historical contract intake and viewing, independent of signing tasks."""

import re
from contextlib import suppress
from datetime import datetime
from hashlib import sha256
from json import dumps
from tempfile import SpooledTemporaryFile
from zipfile import ZIP_STORED, ZipFile
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import CharField, Exists, OuterRef, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast
from django.http import FileResponse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import business_operations_for_object, record_business_operation
from modules.iam import services as iam
from modules.integration import services as integration_services
from modules.integration.services import validate_direct_contract_pdf
from modules.organization.models import Organization

from ..contract_execution_policy import contract_execution
from ..models import EmploymentContract, PendingOnboarding, RenewalSigningAttempt
from .contract_exit import apply_historical_contract_exit, is_main_contract
from .local_onboarding_account import _archived_contract_path, _visible_onboarding_people
from .onboarding_access import permits_contract_action, permits_historical_contract_read

HISTORICAL_SOURCE = "hr_historical_material"
DIRECT_SOURCE = "fadada_direct"
RENEWAL_SOURCE = "fadada_renewal"
WORD_PDF_SOURCE = "fadada_word_pdf"
EXTERNAL_CLAIMED_SOURCE = "external_claimed"
VALID_CONTRACT_CATEGORIES = frozenset({"MAIN", "AUXILIARY", "TERMINATION", "SPECIAL_CONFIRMATION"})
MAX_ORIGINAL_BYTES = 10 * 1024 * 1024


def _ledger_contracts():
    """Only direct and renewal contracts whose signed result is bound to its original workflow."""
    # Compare the JSON identifiers as text, avoiding integer casts of old malformed receipts.
    direct_receipt = PendingOnboarding.objects.annotate(
        onboarding_ref=Cast("pk", CharField()),
        person_ref=Cast("person_id", CharField()),
        contract_ref=KeyTextTransform("direct_contract_id", "details"),
    ).filter(
        onboarding_ref=KeyTextTransform("onboarding_id", OuterRef("details")),
        person_ref=KeyTextTransform("person_id", OuterRef("details")),
        contract_ref=Cast(OuterRef("pk"), CharField()),
    )
    legacy_direct_receipt = direct_receipt.filter(
        Q(details__formal_candidate_source__isnull=True)
        | Q(details__formal_candidate_source="")
        | Q(details__formal_candidate_source=None)
    )
    renewal_receipt = RenewalSigningAttempt.objects.annotate(
        person_ref=Cast("person_id", CharField())
    ).filter(
        contract_id=OuterRef("pk"),
        person_ref=KeyTextTransform("person_id", OuterRef("details")),
        task_id=KeyTextTransform("task_id", OuterRef("details")),
    )
    return EmploymentContract.objects.filter(
        Q(details__source=HISTORICAL_SOURCE)
        | (
            Q(details__signed_at__isnull=False, details__task_id__isnull=False)
            & ~Q(details__signed_at=None)
            & ~Q(details__signed_at="")
            & ~Q(details__task_id=None)
            & ~Q(details__task_id="")
            & (
                Q(details__source=DIRECT_SOURCE)
                & (
                    Q(details__formal_task_completed=True) & Q(Exists(direct_receipt))
                    | Q(Exists(legacy_direct_receipt))
                )
                | Q(details__source=RENEWAL_SOURCE, details__formal_task_completed=True)
                & Q(Exists(renewal_receipt))
                | (
                    (
                        Q(details__source__in=[WORD_PDF_SOURCE, EXTERNAL_CLAIMED_SOURCE])
                        | Q(render_mode__in=["word_pdf", "external_claimed"])
                    )
                    & (
                        Q(details__state__in=["signed", "archived"])
                        | Q(details__signing_status="signed")
                    )
                )
            )
        )
    )


def _visible_ledger_contracts():
    return _ledger_contracts().filter(
        Q(details__ledger_deleted__isnull=True) | ~Q(details__ledger_deleted=True),
        status="ACTIVE",
    )


def _ledger_facts(contract):
    facts = contract.details
    if facts.get("source") == HISTORICAL_SOURCE:
        return facts
    overrides = facts.get("ledger_correction")
    if not isinstance(overrides, dict):
        return facts
    terms = facts.get("terms")
    terms = terms if isinstance(terms, dict) else {}
    fields = {key: overrides[key] for key in HISTORICAL_METADATA_FIELDS[:-1] if key in overrides}
    corrected_terms = overrides.get("terms")
    if isinstance(corrected_terms, dict):
        terms = {
            **terms,
            **{
                key: corrected_terms[key]
                for key in HISTORICAL_TERM_FIELDS[:-1]
                if key in corrected_terms
            },
        }
    return {**facts, **fields, "terms": terms}


def _effective_signed_main_type(facts, as_of):
    kind = facts.get("contract_type")
    if not isinstance(kind, str) or not kind.strip() or is_main_contract(facts) is not True:
        return None
    try:
        signed = datetime.fromisoformat(facts.get("signed_at"))
    except (TypeError, ValueError):
        return None
    signed_day = (
        signed.astimezone(ZoneInfo("Asia/Shanghai")).date() if signed.tzinfo else signed.date()
    )
    if (
        signed_day > as_of
        or contract_execution("signed", facts.get("terms"), today=as_of)["state"] != "in_effect"
    ):
        return None
    return kind.strip()


def effective_signed_main_contract_types(person_ids, *, as_of, lock=False):
    """按业务日期向受权业务模块提供主合同类型，只投影台账可见且已生效的签署事实。"""
    result = {pid: set() for pid in person_ids}
    if not result:
        return result
    if lock:
        # 经办事务已锁定人员，同时锁住可恢复的记录，避免办理期间删除、恢复或更正主合同。
        records = (
            _ledger_contracts()
            .filter(status__in=("ACTIVE", "DELETED"))
            .select_for_update(of=("self",))
        )
    else:
        records = _visible_ledger_contracts()
    records = records.annotate(person_ref=KeyTextTransform("person_id", "details")).filter(
        person_ref__in=[str(pid) for pid in result]
    )
    for contract in records.only("details", "status").order_by("pk"):
        if not _ledger_deleted(contract) and (
            kind := _effective_signed_main_type(_ledger_facts(contract), as_of)
        ):
            result[int(contract.person_ref)].add(kind)
    return result


def _ledger_deleted(contract):
    return contract.status == "DELETED" or contract.details.get("ledger_deleted") is True


def _ledger_pdf_path(contract):
    path = contract.details.get("ledger_pdf_path")
    if isinstance(path, str) and re.fullmatch(
        rf"hr/contract-ledger/{contract.pk}/[0-9a-f]{{64}}\.pdf", path
    ):
        return path
    return _archived_contract_path(contract)


def _may_read_original(actor, contract, person_id, *, has_original_perm=None, renewal_cache=None):
    allowed = (
        permits_contract_action(actor, "hr.view_employmentcontract_original")
        if has_original_perm is None
        else has_original_perm
    )
    if not allowed:
        return False
    if contract.details.get("source") != RENEWAL_SOURCE:
        if contract.details.get("salary_snapshot") and iam.business_permissions_enabled():
            # A signed ordinary contract can also be the evidence for a manual renewal.
            from ..services import can_access_person_sensitive_field

            return can_access_person_sensitive_field(actor, person_id, "hr.view_person_salary")
        return True
    if renewal_cache is not None and person_id in renewal_cache:
        return renewal_cache[person_id]
    from .renewal_detail import can_read_renewal_original

    result = can_read_renewal_original(actor, person_id)
    if renewal_cache is not None:
        renewal_cache[person_id] = result
    return result


def _people_matching(actor, search):
    return _visible_onboarding_people(actor).filter(
        Q(name__icontains=search) | Q(employee_no__icontains=search)
    )


def _can_add(actor):
    return permits_contract_action(actor, "hr.add_employmentcontract")


def historical_contract_people(actor, *, search):
    if not permits_historical_contract_read(actor):
        raise PermissionDenied
    if not _can_add(actor):
        raise PermissionDenied
    rows = (
        _people_matching(actor, search)
        .order_by("name", "pk")
        .values_list("pk", "name", "employee_no")[:25]
    )
    return [
        {"id": pk, "label": f"{name} · {number}" if number else name} for pk, name, number in rows
    ]


def list_historical_contracts(
    actor,
    *,
    search,
    offset,
    person_id=None,
    include_deleted=False,
    contract_type="",
    signing_status="",
    execution_state="",
):
    if not permits_historical_contract_read(actor):
        raise PermissionDenied
    can_add = _can_add(actor)
    can_edit = permits_contract_action(actor, "hr.change_employmentcontract")
    visible_people = _visible_onboarding_people(actor)
    people = visible_people
    if person_id is not None:
        people = people.filter(pk=person_id)
    search = search.strip()
    records = (
        _ledger_contracts().filter(status__in=["ACTIVE", "DELETED"])
        if include_deleted and can_edit
        else _visible_ledger_contracts()
    ).annotate(person_ref=KeyTextTransform("person_id", "details"))
    refs = people.annotate(person_ref=Cast("pk", CharField())).values("person_ref")
    base_records = records.filter(person_ref__in=refs)
    found_types = {"劳动合同", "实习生协议", "兼职劳务合同"}
    for base_type, corrected_type in base_records.values_list(
        "details__contract_type", "details__ledger_correction__contract_type"
    ).distinct():
        resolved = corrected_type if corrected_type is not None else base_type
        if isinstance(resolved, str) and resolved.strip():
            found_types.add(resolved.strip())
    records = base_records
    if search:
        matching_people = people.filter(
            Q(name__icontains=search) | Q(employee_no__icontains=search)
        )
        matching_refs = matching_people.annotate(person_ref=Cast("pk", CharField())).values(
            "person_ref"
        )
        records = records.filter(
            Q(person_ref__in=matching_refs)
            | Q(details__contract_number__icontains=search)
            | Q(details__ledger_correction__contract_number__icontains=search)
        )
    # 合同执行状态和覆盖后的字段要按 Python 规则精确判断，无法完全下推；
    # 但常见列表没有任何筛选，这时直接让 SQL 计数和分页，不再把整张表捞进内存。
    if signing_status == "signed":
        records = records.filter(
            Q(details__signed_at__isnull=False)
            | Q(details__ledger_correction__signed_at__isnull=False)
        )
    if contract_type.strip():
        records = records.filter(
            Q(details__contract_type__icontains=contract_type.strip())
            | Q(details__ledger_correction__contract_type__icontains=contract_type.strip())
        )
    python_filter = bool(execution_state) or bool(contract_type.strip()) or bool(signing_status)
    ordered = records.order_by("-pk")
    all_records = list(ordered if python_filter else ordered[offset : offset + 25])
    by_id = visible_people.in_bulk([int(contract.person_ref) for contract in all_records])
    company_ids_needed = set()
    for contract in all_records:
        c_facts = _ledger_facts(contract)
        cid_val = c_facts.get("company_id")
        if isinstance(cid_val, int):
            company_ids_needed.add(cid_val)
    company_names = (
        dict(
            Organization.objects.filter(pk__in=company_ids_needed).values_list(
                "organization_id", "organization_name"
            )
        )
        if company_ids_needed
        else {}
    )
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    export_access = permits_contract_action(actor, "hr.export_employmentcontracts")
    has_original_perm = permits_contract_action(actor, "hr.view_employmentcontract_original")
    renewal_original_cache = {}
    items = []
    for contract in all_records:
        person = by_id.get(int(contract.person_ref))
        if person is None:
            continue
        facts = _ledger_facts(contract)
        if contract_type.strip().casefold() not in str(facts.get("contract_type") or "").casefold():
            continue
        signed = bool(facts.get("signed_at"))
        execution = contract_execution(
            "signed" if signed else "unknown", facts.get("terms"), today=today
        )
        actual_signing_status = "signed" if signed else "unknown"
        if signing_status and not (
            signing_status == actual_signing_status or signing_status == "unsigned" and not signed
        ):
            continue
        if execution_state and execution["state"] != execution_state:
            continue
        has_original = _ledger_pdf_path(contract) is not None
        may_read_original = _may_read_original(
            actor,
            contract,
            person.pk,
            has_original_perm=has_original_perm,
            renewal_cache=renewal_original_cache,
        )
        deleted = _ledger_deleted(contract)
        terms = facts.get("terms")
        terms = terms if isinstance(terms, dict) else {}
        items.append(
            {
                "id": contract.pk,
                "person_name": person.name,
                "employee_no": person.employee_no,
                "contract_type": facts.get("contract_type") or "",
                "contract_number": facts.get("contract_number"),
                "contract_form": facts.get("contract_form") or "",
                "affiliation": facts.get("affiliation") or "",
                "company_id": facts.get("company_id")
                if isinstance(facts.get("company_id"), int)
                else None,
                "company_name": company_names.get(facts.get("company_id"), "")
                if isinstance(facts.get("company_id"), int)
                else "",
                "contract_category": str(facts.get("contract_category") or ""),
                "replaces_contract_id": facts.get("replaces_contract_id")
                if isinstance(facts.get("replaces_contract_id"), int)
                else None,
                "terminates_contract_id": facts.get("terminates_contract_id")
                if isinstance(facts.get("terminates_contract_id"), int)
                else None,
                "pending_review": bool(facts.get("pending_review", False)),
                "pending_review_reason": str(facts.get("pending_review_reason") or ""),
                "signed_at": facts.get("signed_at"),
                "execution": execution,
                "contractual_ends_on": contract_execution(
                    "signed",
                    {
                        key: value
                        for key, value in terms.items()
                        if key != "replacement_effective_on"
                    },
                    today=today,
                )["ends_on"],
                "provider_managed": facts.get("source") != HISTORICAL_SOURCE,
                "has_original": has_original,
                "can_view_original": has_original and may_read_original,
                "can_download_original": has_original and export_access and may_read_original,
                "revision": facts.get("historical_revision", 0),
                "can_edit": can_edit and not deleted,
                "can_replace_original": can_edit and not deleted and may_read_original,
                "deleted": deleted,
                "can_restore": can_edit and deleted,
            }
        )
    count = len(items) if python_filter else records.count()
    return {
        "items": items[offset : offset + 25] if python_filter else items,
        "count": count,
        "can_add": can_add,
        "contract_types": sorted(found_types),
    }


def set_historical_contract_deleted(actor, contract_id, *, deleted, reason, expected_revision):
    if not permits_historical_contract_read(actor) or not permits_contract_action(
        actor, "hr.change_employmentcontract"
    ):
        raise PermissionDenied
    reason = reason.strip()
    if not reason:
        raise HttpError(422, "请填写删除或恢复依据")
    with transaction.atomic():
        contract = (
            _ledger_contracts()
            .select_for_update()
            .filter(pk=contract_id, status__in=["ACTIVE", "DELETED"])
            .first()
        )
        person_id = contract.details.get("person_id") if contract else None
        if (
            contract is None
            or type(person_id) is not int
            or not _visible_onboarding_people(actor).filter(pk=person_id).exists()
        ):
            raise HttpError(404, "未找到可维护的历史合同")
        revision = contract.details.get("historical_revision", 0)
        if revision != expected_revision:
            raise HttpError(409, "合同记录已更新，请刷新后再办理")
        target_status = "DELETED" if deleted else "ACTIVE"
        if _ledger_deleted(contract) == deleted:
            return {"id": contract.pk}
        before = {"status": "ACTIVE" if deleted else "DELETED", "revision": revision}
        contract.details = {**contract.details, "historical_revision": revision + 1}
        fields = ["details", "updated_at"]
        contract.details["ledger_deleted"] = deleted
        if contract.status == "DELETED" and not deleted:
            contract.status = "ACTIVE"
            fields.append("status")
        contract.save(update_fields=fields)
        if not deleted:
            apply_historical_contract_exit(contract, _ledger_facts(contract))
        record_business_operation(
            actor=actor,
            action=(
                "employment_contract.historical_deleted"
                if deleted
                else "employment_contract.historical_restored"
            ),
            object_type="employment_contract",
            object_id=contract.pk,
            before=before,
            after={"status": target_status, "revision": revision + 1},
            reason=reason,
        )
        return {"id": contract.pk}


def export_historical_contracts(actor, contract_ids):
    if not permits_historical_contract_read(actor):
        raise PermissionDenied
    if not permits_contract_action(actor, "hr.view_employmentcontract_original"):
        raise PermissionDenied
    if not permits_contract_action(actor, "hr.export_employmentcontracts"):
        raise PermissionDenied
    ids = set(contract_ids)
    if not ids or len(ids) > 30 or min(ids) <= 0:
        raise HttpError(422, "请选择 1 到 30 份历史合同")
    people = _visible_onboarding_people(actor)
    records = list(_visible_ledger_contracts().filter(pk__in=ids).order_by("pk"))
    person_ids = [contract.details.get("person_id") for contract in records]
    visible_people = people.filter(pk__in=person_ids).in_bulk()
    if len(records) != len(ids) or any(person_id not in visible_people for person_id in person_ids):
        raise PermissionDenied
    if any(
        not _may_read_original(actor, contract, contract.details["person_id"])
        for contract in records
    ):
        raise PermissionDenied
    archive = SpooledTemporaryFile(max_size=8 * 1024 * 1024)  # noqa: SIM115
    manifest = []
    versions = {}
    try:
        with ZipFile(archive, "w", compression=ZIP_STORED) as output:
            for contract in records:
                person = visible_people[contract.details["person_id"]]
                path = _ledger_pdf_path(contract)
                item = {
                    "contract_id": contract.pk,
                    "employee_no": person.employee_no,
                    "contract_number": _ledger_facts(contract).get("contract_number"),
                    "issue": "未归档原件",
                }
                if path:
                    try:
                        with default_storage.open(path, "rb") as stream:
                            content = stream.read(25 * 1024 * 1024 + 1)
                    except integration_services.STORAGE_IO_ERRORS:
                        item["issue"] = "归档文件不可用"
                    else:
                        if content and len(content) <= 25 * 1024 * 1024:
                            filename = f"contract-{contract.pk}.pdf"
                            output.writestr(filename, content)
                            item["issue"] = None
                            item["file"] = filename
                            versions[str(contract.pk)] = path.rsplit("/", 1)[1].removesuffix(".pdf")
                        else:
                            item["issue"] = "归档文件为空或超出导出大小"
                manifest.append(item)
            output.writestr("manifest.json", dumps(manifest, ensure_ascii=False, indent=2))
        record_business_operation(
            actor=actor,
            action="employment_contract.originals_exported",
            object_type="employment_contract_export",
            object_id=records[0].pk,
            after={
                "contract_ids": sorted(ids),
                "document_versions": versions,
                "missing_count": len(ids) - len(versions),
            },
        )
        if not versions:
            raise HttpError(409, "所选历史合同原件均不可用，请核对归档状态后重试")
        if (
            not permits_historical_contract_read(actor)
            or not permits_contract_action(actor, "hr.view_employmentcontract_original")
            or not permits_contract_action(actor, "hr.export_employmentcontracts")
            or _visible_onboarding_people(actor).filter(pk__in=person_ids).count()
            != len(set(person_ids))
            or _visible_ledger_contracts().filter(pk__in=ids).count() != len(ids)
            or any(
                not _may_read_original(actor, contract, contract.details["person_id"])
                for contract in records
            )
        ):
            raise PermissionDenied
        archive.seek(0)
        response = FileResponse(
            archive,
            as_attachment=True,
            filename="historical-employment-contracts.zip",
            content_type="application/zip",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    except Exception:
        archive.close()
        raise


@sensitive_variables()
def _validate_historical_material(payload, upload):
    reason = payload.reason.strip()
    if not reason:
        raise HttpError(422, "请填写历史合同的来源或更正依据")
    if payload.signed_at and (
        timezone.is_naive(payload.signed_at) or payload.signed_at > timezone.now()
    ):
        raise HttpError(422, "签署时间须包含时区且不能晚于当前时间")
    if payload.starts_on and payload.ends_on and payload.ends_on < payload.starts_on:
        raise HttpError(422, "截止日期不能早于开始日期")
    if payload.term_type == "open_ended" and payload.ends_on:
        raise HttpError(422, "无固定期限不能同时填写截止日期")
    data = upload.read(MAX_ORIGINAL_BYTES + 1) if upload else None
    if upload and (
        not data or len(data) > MAX_ORIGINAL_BYTES or not validate_direct_contract_pdf(data)
    ):
        raise HttpError(422, "请上传有效的合同 PDF，文件大小上限为 10 MB")
    return reason, data


def _historical_fields(payload):
    fields = {
        "contract_number": payload.contract_number.strip() or None,
        "contract_type": payload.contract_type.strip(),
        "contract_form": payload.contract_form.strip(),
        "affiliation": payload.affiliation.strip(),
        "signed_at": payload.signed_at.isoformat() if payload.signed_at else None,
        "terms": {
            "term_type": payload.term_type,
            "starts_on": payload.starts_on.isoformat() if payload.starts_on else None,
            "ends_on": payload.ends_on.isoformat() if payload.ends_on else None,
        },
    }
    company_id = getattr(payload, "company_id", None)
    if company_id is not None:
        if not Organization.objects.filter(pk=company_id).exists():
            raise HttpError(422, "指定的签约主体公司不存在")
        fields["company_id"] = int(company_id)
    category = getattr(payload, "contract_category", None)
    if category is not None:
        cat_clean = str(category).strip().upper()
        if cat_clean and cat_clean not in VALID_CONTRACT_CATEGORIES:
            raise HttpError(422, "不支持的合同分类")
        if cat_clean:
            fields["contract_category"] = cat_clean
    replaces_id = getattr(payload, "replaces_contract_id", None)
    if replaces_id is not None:
        fields["replaces_contract_id"] = int(replaces_id)
    terminates_id = getattr(payload, "terminates_contract_id", None)
    if terminates_id is not None:
        fields["terminates_contract_id"] = int(terminates_id)
    pending_review = getattr(payload, "pending_review", None)
    if pending_review is not None:
        fields["pending_review"] = bool(pending_review)
    pending_reason = getattr(payload, "pending_review_reason", None)
    if pending_reason is not None:
        fields["pending_review_reason"] = str(pending_reason).strip()[:300]
    return fields


HISTORICAL_TERM_FIELDS = ("term_type", "starts_on", "ends_on", "termination_effective_on")
HISTORICAL_METADATA_FIELDS = (
    "contract_number",
    "contract_type",
    "contract_form",
    "affiliation",
    "company_id",
    "contract_category",
    "signed_at",
)
HISTORICAL_AUDIT_FIELDS = HISTORICAL_METADATA_FIELDS + HISTORICAL_TERM_FIELDS + ("status",)


def _historical_audit_values(facts, original_path):
    terms = facts.get("terms")
    terms = terms if isinstance(terms, dict) else {}
    return {
        **{key: facts.get(key) for key in HISTORICAL_METADATA_FIELDS},
        **{key: terms.get(key) for key in HISTORICAL_TERM_FIELDS},
        "original_digest": original_path.rsplit("/", 1)[-1].removesuffix(".pdf")
        if original_path
        else None,
    }


def _historical_delta(previous, updated, previous_path, updated_path):
    before = _historical_audit_values(previous, previous_path)
    after = _historical_audit_values(updated, updated_path)
    fields = [key for key in before if before[key] != after[key]]
    return {key: before[key] for key in fields}, {key: after[key] for key in fields}


def _number_is_in_use(person_id, number, *, excluding=None):
    return (
        bool(number)
        and EmploymentContract.objects.filter(details__person_id=person_id)
        .filter(
            Q(details__contract_number=number)
            | Q(details__ledger_correction__contract_number=number)
        )
        .exclude(pk=excluding)
        .exists()
    )


@sensitive_variables()
def add_historical_contract(actor, payload, upload):
    if not permits_historical_contract_read(actor) or not _can_add(actor):
        raise PermissionDenied
    reason, data = _validate_historical_material(payload, upload)
    digest = sha256(data).hexdigest() if data else None
    number = payload.contract_number.strip() or None
    request_values = payload.model_dump(mode="json", exclude={"request_key"})
    fingerprint = sha256(repr((sorted(request_values.items()), digest)).encode()).hexdigest()

    saved_path = None
    try:
        with transaction.atomic():
            person = (
                _visible_onboarding_people(actor)
                .select_for_update()
                .filter(pk=payload.person_id)
                .first()
            )
            if person is None:
                raise PermissionDenied
            existing = EmploymentContract.objects.filter(
                details__source=HISTORICAL_SOURCE,
                details__person_id=person.pk,
                details__request_key=str(payload.request_key),
            ).first()
            if existing:
                if existing.details.get("submission_digest") != fingerprint:
                    raise HttpError(409, "此补录请求已使用，请刷新后核对")
                return {"id": existing.pk}
            if _number_is_in_use(person.pk, number):
                raise HttpError(409, "该人员已有同编号的合同，请先核对来源")
            contract = EmploymentContract.objects.create(
                details={
                    "source": HISTORICAL_SOURCE,
                    "person_id": person.pk,
                    "employee_no": person.employee_no,
                    "request_key": str(payload.request_key),
                    "submission_digest": fingerprint,
                    **_historical_fields(payload),
                }
            )
            if data:
                name = f"hr/direct-contracts/{contract.pk}/{digest}.pdf"
                saved_path = default_storage.save(name, ContentFile(data))
                if saved_path != name:
                    raise HttpError(409, "合同原件存储位置发生冲突")
                contract.details = {**contract.details, "pdf_path": saved_path}
                contract.save(update_fields=["details", "updated_at"])
            apply_historical_contract_exit(contract, contract.details)
            from modules.payroll import services as payroll_services

            payroll_services.withdraw_person_calculated_drafts(person.pk)
            record_business_operation(
                actor=actor,
                action="employment_contract.historical_added",
                object_type="employment_contract",
                object_id=contract.pk,
                after={"person_id": person.pk, "has_original": bool(data)},
                reason=reason,
            )
            return {"id": contract.pk}
    except Exception:
        if saved_path:
            with suppress(OSError):
                default_storage.delete(saved_path)
        raise


@sensitive_variables()
def update_historical_contract(actor, contract_id, payload, upload):
    if not permits_historical_contract_read(actor) or not permits_contract_action(
        actor, "hr.change_employmentcontract"
    ):
        raise PermissionDenied
    if upload is not None and not permits_contract_action(
        actor, "hr.view_employmentcontract_original"
    ):
        raise PermissionDenied
    reason, data = _validate_historical_material(payload, upload)
    next_fields = _historical_fields(payload)
    saved_path = None
    try:
        with transaction.atomic():
            candidates = _visible_ledger_contracts().filter(pk=contract_id)
            person_id = candidates.values_list("details__person_id", flat=True).first()
            if (
                type(person_id) is not int
                or not _visible_onboarding_people(actor)
                .select_for_update()
                .filter(pk=person_id)
                .first()
            ):
                raise HttpError(404, "未找到可维护的历史合同")
            contract = candidates.select_for_update().filter(details__person_id=person_id).first()
            if contract is None:
                raise HttpError(404, "未找到可维护的历史合同")
            original_facts = contract.details
            facts = _ledger_facts(contract)
            provider_managed = facts.get("source") != HISTORICAL_SOURCE
            if provider_managed:
                # Signing evidence and lifecycle events stay with the provider workflows.
                next_fields.pop("signed_at", None)
            if data and not _may_read_original(actor, contract, person_id):
                raise PermissionDenied
            revision = original_facts.get("historical_revision", 0)
            if revision != payload.expected_revision:
                raise HttpError(409, "合同已被更新，请刷新后重试")
            previous_terms = facts.get("terms")
            if isinstance(previous_terms, dict):
                next_fields["terms"] = {**previous_terms, **next_fields["terms"]}
            terms = next_fields["terms"]
            replacement = terms.get("replacement_effective_on")
            if replacement and (
                not payload.starts_on or payload.starts_on.isoformat() >= replacement
            ):
                raise HttpError(409, "原合同开始日须早于已登记的替代生效日")
            if (
                facts.get("replaces_contract_id")
                and facts.get("replacement_effective_on")
                and terms.get("starts_on") != facts["replacement_effective_on"]
            ):
                raise HttpError(409, "续签合同开始日须与已登记的替代生效日一致")
            if not provider_managed and not next_fields.get("signed_at"):
                from ..models import ContractRenewal

                linked_completed_renewal = bool(
                    facts.get("replaces_contract_id")
                    or ContractRenewal.objects.filter(
                        status="ACTIVE",
                        details__new_contract_id=contract.pk,
                        details__stage="已完成",
                    ).exists()
                )
                if linked_completed_renewal:
                    raise HttpError(
                        409, "已完成续签替代的合同不可清空签署时间，请核对续签与替代关系"
                    )
            cleared_stale_exit_link = False
            exit_link = original_facts.get("exit_link") or {}
            if (
                payload.termination_effective_on is None
                and exit_link.get("state") == "applied"
                and exit_link.get("effective_on")
                and terms.get("termination_effective_on") == exit_link.get("effective_on")
            ):
                auto_term = exit_link["effective_on"]
                new_start = terms.get("starts_on")
                new_end = terms.get("ends_on")
                if (isinstance(new_start, str) and new_start > auto_term) or (
                    isinstance(new_end, str) and new_end < auto_term
                ):
                    terms = dict(terms)
                    prev_auto = exit_link.get("previous_termination")
                    if isinstance(prev_auto, dict) and prev_auto.get("termination_effective_on"):
                        terms.update(prev_auto)
                    else:
                        terms.pop("termination_effective_on", None)
                        terms.pop("termination_source", None)
                    next_fields["terms"] = terms
                    cleared_stale_exit_link = True
            if payload.termination_effective_on is not None and not provider_managed:
                exit_link = facts.get("exit_link") or {}
                if (
                    exit_link.get("state") == "applied"
                    and payload.termination_effective_on.isoformat() > exit_link["effective_on"]
                ):
                    raise HttpError(409, "终止日期不能晚于已生效的离职日期")
                terms["termination_effective_on"] = payload.termination_effective_on.isoformat()
            if terms.get("termination_effective_on"):
                execution = contract_execution(
                    "signed" if provider_managed or payload.signed_at else "unknown",
                    terms,
                    today=timezone.localdate(timezone=ZoneInfo("Asia/Shanghai")),
                )
                termination = execution["termination_effective_on"]
                if execution["issue"] or (
                    execution["ends_on"] and termination > execution["ends_on"]
                ):
                    raise HttpError(422, "终止日期必须在已核验的合同有效期内")
            changed = [key for key in next_fields if next_fields[key] != facts.get(key)]
            if cleared_stale_exit_link and "terms" not in changed:
                changed.append("terms")
            if "contract_number" in changed and _number_is_in_use(
                person_id, next_fields["contract_number"], excluding=contract_id
            ):
                raise HttpError(409, "该人员已有同编号的合同，请先核对来源")
            previous_path = _ledger_pdf_path(contract)
            current_path = previous_path
            updated = dict(original_facts)
            if cleared_stale_exit_link:
                updated.pop("exit_link", None)
                if isinstance(updated.get("terms"), dict):
                    raw_terms = dict(updated["terms"])
                    prev_auto = exit_link.get("previous_termination")
                    if isinstance(prev_auto, dict) and prev_auto.get("termination_effective_on"):
                        raw_terms.update(prev_auto)
                    else:
                        raw_terms.pop("termination_effective_on", None)
                        raw_terms.pop("termination_source", None)
                    updated["terms"] = raw_terms
            if provider_managed:
                if changed:
                    # Store corrected dates independently of past and future signing receipts.
                    updated["ledger_correction"] = {
                        **next_fields,
                        "terms": {key: terms.get(key) for key in HISTORICAL_TERM_FIELDS[:-1]},
                    }
            else:
                updated.update(next_fields)
            if data:
                directory = "contract-ledger" if provider_managed else "direct-contracts"
                path = f"hr/{directory}/{contract.pk}/{sha256(data).hexdigest()}.pdf"
                if path != previous_path:
                    if not default_storage.exists(path):
                        saved_path = default_storage.save(path, ContentFile(data))
                        if saved_path != path:
                            raise HttpError(409, "合同原件存储位置发生冲突")
                    known = list(original_facts.get("historical_original_versions", []))
                    if previous_path and previous_path not in known:
                        known.append(previous_path)
                    updated["ledger_pdf_path" if provider_managed else "pdf_path"] = path
                    updated["historical_original_versions"] = known
                    current_path = path
                    changed.append("original")
            if changed:
                contract.details = updated
                if not apply_historical_contract_exit(contract, _ledger_facts(contract)):
                    updated["historical_revision"] = revision + 1
                    contract.save(update_fields=["details", "updated_at"])
                from modules.payroll import services as payroll_services

                payroll_services.withdraw_person_calculated_drafts(person_id)
                before, after = _historical_delta(
                    facts, _ledger_facts(contract), previous_path, current_path
                )
                record_business_operation(
                    actor=actor,
                    action="employment_contract.historical_updated",
                    object_type="employment_contract",
                    object_id=contract_id,
                    before={"revision": revision, "has_original": bool(previous_path), **before},
                    after={
                        "revision": revision + 1,
                        "has_original": bool(current_path),
                        "changed_fields": changed,
                        **after,
                    },
                    reason=reason,
                )
        return {"id": contract_id}
    except Exception:
        if saved_path:
            with suppress(OSError):
                default_storage.delete(saved_path)
        raise


def list_historical_contract_changes(actor, contract_id, *, offset):
    if not permits_historical_contract_read(actor) or not permits_contract_action(
        actor, "hr.change_employmentcontract"
    ):
        raise PermissionDenied
    person_id = (
        _ledger_contracts()
        .filter(pk=contract_id, status__in=["ACTIVE", "DELETED"])
        .values_list("details__person_id", flat=True)
        .first()
    )
    if (
        type(person_id) is not int
        or not _visible_onboarding_people(actor).filter(pk=person_id).exists()
    ):
        raise HttpError(404, "未找到可维护的历史合同")

    fields = HISTORICAL_AUDIT_FIELDS
    contract = EmploymentContract.objects.get(pk=contract_id)
    if _may_read_original(actor, contract, person_id):
        fields += ("original_digest",)
    rows = (
        business_operations_for_object(
            actor=actor, object_type="employment_contract", object_id=contract_id
        )
        .filter(
            action__in=[
                "employment_contract.historical_updated",
                "employment_contract.historical_deleted",
                "employment_contract.historical_restored",
            ]
        )
        .order_by("-pk")
    )
    count = rows.count()
    items = [
        {
            "id": row.pk,
            "actor_id": row.actor_id,
            "created_at": row.created_at,
            "revision": row.after.get("revision"),
            "reason": row.reason,
            "changes": [
                {"field": field, "before": row.before[field], "after": row.after[field]}
                for field in fields
                if field in row.before and field in row.after
            ],
        }
        for row in rows[offset : offset + 25]
    ]
    return {
        "count": count,
        "items": iam.attach_user_names(items),
    }


def view_historical_contract_pdf(actor, contract_id, *, download=True, version=None):
    if not permits_historical_contract_read(actor):
        raise PermissionDenied
    if not permits_contract_action(actor, "hr.view_employmentcontract_original") or (
        download and not permits_contract_action(actor, "hr.export_employmentcontracts")
    ):
        raise PermissionDenied
    allowed = (
        _ledger_contracts().filter(status__in=["ACTIVE", "DELETED"])
        if permits_contract_action(actor, "hr.change_employmentcontract")
        else _visible_ledger_contracts()
    )
    contract = allowed.filter(pk=contract_id).first()
    if (
        not contract
        or type(contract.details.get("person_id")) is not int
        or not _visible_onboarding_people(actor).filter(pk=contract.details["person_id"]).exists()
    ):
        raise HttpError(404, "未找到可查看的合同原件")
    if not _may_read_original(actor, contract, contract.details["person_id"]):
        raise PermissionDenied
    path = _ledger_pdf_path(contract)
    if version is not None:
        if not isinstance(version, str) or not re.fullmatch(r"[0-9a-f]{64}", version):
            raise HttpError(422, "合同原件版本无效")
        known = contract.details.get("historical_original_versions")
        known = known if isinstance(known, list) else []
        source_path = _archived_contract_path(contract)
        requested = next(
            (
                option
                for option in [path, source_path, *known]
                if isinstance(option, str)
                and option.rsplit("/", 1)[-1] == f"{version}.pdf"
                and (
                    option in {path, source_path}
                    or _archived_contract_path(contract, path=option)
                    or re.fullmatch(
                        rf"hr/(?:direct-contracts|contract-ledger|contracts/word-pdf)/{contract.pk}/[0-9a-f]{{16,64}}\.pdf",
                        option,
                    )
                )
            ),
            None,
        )
        if requested is None:
            raise HttpError(404, "未找到该版本的合同原件")
        path = requested
    if not path:
        raise HttpError(404, "该历史合同尚无原件")
    try:
        stream = default_storage.open(path, "rb")
    except FileNotFoundError:
        raise HttpError(404, "归档文件暂不可用") from None
    response = FileResponse(
        stream,
        as_attachment=download,
        filename=f"contract-{contract.pk}.pdf",
        content_type="application/pdf",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response
