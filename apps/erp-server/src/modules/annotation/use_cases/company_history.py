"""Explicit reviewed attribution. Never infer identity from a display name."""

import hashlib
import json
import re

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, OperationalError, connection, transaction
from django.utils.dateparse import parse_datetime

from modules.audit.services import record_business_operation
from modules.iam.services import (
    business_has_permission,
    business_permissions_enabled,
    project_has_permission,
)

from .. import models
from .customer_companies import basic_company_snapshot

SOURCE_NAMES = (
    "Customer",
    "ProjectRequirement",
    "ProjectAcceptance",
    "Project",
    "CustomerContact",
    "CustomerContactVisit",
    "ProjectInitiationRequest",
    "AcceptanceBatch",
    "AcceptanceApprovalGroup",
    "AcceptanceApprovalMember",
    "AcceptanceBillingRequest",
    "SettlementInvoice",
    "BillingApplication",
    "BillingApplicationMember",
    "Invoice",
    "ContractReadRecord",
    "ProjectCustomerContact",
    "ProjectCustomerHistory",
    "ApplicationCustomerContactReference",
    "ApplicationCustomerCompanyReference",
)
SOURCES = {name.lower(): getattr(models, name) for name in SOURCE_NAMES}
READ_ONLY = {
    "billingapplication",
    "billingapplicationmember",
    "invoice",
    "projectrequirement",
    "projectacceptance",
    "contractreadrecord",
    "acceptanceapprovalmember",
    "projectcustomercontact",
    "projectcustomerhistory",
    "applicationcustomercontactreference",
    "applicationcustomercompanyreference",
}


class ReconciliationConflict(Exception):
    pass


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, cls=DjangoJSONEncoder, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _allowed(actor, code):
    checker = business_has_permission if business_permissions_enabled() else project_has_permission
    return actor.is_active and checker(actor, "annotation." + code)


def _authorize(actor):
    if not _allowed(actor, "reconcile_customer_companies"):
        raise PermissionDenied


def _values(row):
    return {field.attname: getattr(row, field.attname) for field in row._meta.concrete_fields}


def _references(row):
    refs = []
    for model in SOURCES.values():
        for field in model._meta.concrete_fields:
            if field.is_relation and field.related_model is type(row):
                for other in model.objects.filter(**{field.attname: row.pk}).order_by("pk"):
                    refs.append(
                        {
                            "model": model._meta.model_name,
                            "id": other.pk,
                            "field": field.attname,
                            "digest": _digest(_values(other)),
                        }
                    )
    for field in row._meta.concrete_fields:
        if field.is_relation and field.related_model in SOURCES.values():
            related_id = getattr(row, field.attname)
            if related_id is not None:
                related = field.related_model.objects.get(pk=related_id)
                refs.append(
                    {
                        "model": related._meta.model_name,
                        "id": related.pk,
                        "field": field.attname,
                        "direction": "parent",
                        "digest": _digest(_values(related)),
                    }
                )
    return refs


def _snapshot(row):
    raw = _values(row)
    references = _references(row)
    safe = {
        key: value
        for key, value in raw.items()
        if key.endswith("_id")
        or key
        in {
            "id",
            "version",
            "status",
            "created_at",
            "updated_at",
            "customer_code",
            "company_code",
            "project_code",
        }
    }
    # Contract company_id is OUR operating organization, never a customer company.
    if isinstance(row, models.ContractReadRecord):
        safe["operating_company_id"] = safe.pop("company_id")
    return json.loads(
        json.dumps(
            {
                "model": row._meta.model_name,
                "id": row.pk,
                "version": raw.get("version"),
                "original": safe,
                "record_digest": _digest(raw),
                "references": references,
                "digest": _digest([raw, references]),
            },
            cls=DjangoJSONEncoder,
        )
    )


def _authorize_source(actor, row):
    name = row._meta.model_name
    if name == "customercontactvisit" and not _allowed(actor, "view_customer_visits"):
        raise PermissionDenied
    if isinstance(row, models.Customer):
        from .customer_access import require_customer_operation

        require_customer_operation(actor, "view_customers")
    if isinstance(row, models.CustomerContact):
        from .customer_contacts import _contacts

        if not _contacts(actor).filter(pk=row.pk).exists():
            raise PermissionDenied
    if isinstance(row, models.ProjectInitiationRequest):
        from .applications import visible_applications

        if not visible_applications(actor).filter(pk=row.pk).exists():
            raise PermissionDenied
    if isinstance(row, models.ContractReadRecord) and not _allowed(actor, "view_contracts"):
        raise PermissionDenied
    project_ids = set()
    if isinstance(row, models.Customer):
        project_ids.update(row.projects.values_list("pk", flat=True))
    if isinstance(row, models.Project):
        project_ids.add(row.pk)
    if getattr(row, "project_id", None):
        project_ids.add(row.project_id)
    if isinstance(row, models.SettlementInvoice) and row.group_id:
        project_ids.update(row.group.members.values_list("batch__project_id", flat=True))
    if isinstance(row, models.SettlementInvoice) and row.billing_application_id:
        project_ids.update(
            row.billing_application.members.values_list("batch__project_id", flat=True)
        )
    if isinstance(row, models.BillingApplication):
        project_ids.update(row.members.values_list("batch__project_id", flat=True))
    if isinstance(row, models.BillingApplicationMember):
        project_ids.update(row.application.members.values_list("batch__project_id", flat=True))
    if isinstance(row, models.AcceptanceApprovalGroup):
        project_ids.update(row.members.values_list("batch__project_id", flat=True))
    if getattr(row, "batch_id", None):
        project_ids.add(row.batch.project_id)
    if project_ids:
        from .access import visible_projects

        if project_ids - set(
            visible_projects(actor).filter(pk__in=project_ids).values_list("pk", flat=True)
        ):
            raise PermissionDenied


def customer_company_preflight(actor, *, sources=None):
    _authorize(actor)
    items = []
    selected = (
        sources
        if sources is not None
        else [
            {"model": name, "id": pk}
            for name, model in SOURCES.items()
            for pk in model.objects.order_by("pk").values_list("pk", flat=True)
        ]
    )
    for spec in selected:
        row = SOURCES[spec["model"]].objects.get(pk=spec["id"])
        _authorize_source(actor, row)
        items.append(
            _snapshot(row)
            | {
                "status": "PENDING",
                "reason": "READ_ONLY_PROVENANCE"
                if row._meta.model_name in READ_ONLY
                else "REVIEW_REQUIRED",
            }
        )
    return {
        "schema_version": 1,
        "items": items,
        "baseline": {"selected_count": len(items), "selected_digest": _digest(items)},
    }


def _invariants():
    result = {}
    for name, model in SOURCES.items():
        amounts = [
            f.attname
            for f in model._meta.concrete_fields
            if f.get_internal_type() == "DecimalField"
        ]
        rows = list(model.objects.order_by("pk").values_list("pk", *amounts))
        result[name] = {"count": len(rows), "ids_and_amounts_digest": _digest(rows)}
    return result


def resolved_attribution(record):
    if getattr(record, "company_id", None) is not None:
        return None
    return (
        models.CompanyHistoricalAttribution.objects.select_related("company__customer")
        .filter(source_model=record._meta.model_name, source_id=record.pk, review__status="APPLIED")
        .first()
    )


def resolved_company_id(record):
    if getattr(record, "company_id", None) is not None:
        return record.company_id
    attribution = resolved_attribution(record)
    return attribution.company_id if attribution else None


def _check_company(row, company):
    if _company_ids(getattr(row, "company_snapshot", {})) - {company.pk}:
        raise ReconciliationConflict("FROZEN_SNAPSHOT_CONFLICT")
    existing = getattr(row, "company_id", None)
    if existing is not None:
        raise ReconciliationConflict("EFFECTIVE_RELATION_USE_CORRECTION")
    prior = resolved_attribution(row)
    if prior:
        raise ReconciliationConflict("ALREADY_ATTRIBUTED")
    related = []
    if isinstance(row, models.Project):
        related += list(models.AcceptanceBatch.objects.filter(project=row))
        related += list(models.SettlementInvoice.objects.filter(project=row))
        related += [link.contact for link in row.customer_contacts.select_related("contact")]
    elif isinstance(row, models.CustomerContact):
        for history in row.project_history.all():
            if (_company_ids(history.before) | _company_ids(history.after)) - {company.pk}:
                raise ReconciliationConflict("HISTORICAL_COMPANY_CONFLICT")
        related += [link.project for link in row.project_roles.select_related("project")]
        related += [history.project for history in row.project_history.select_related("project")]
        related += list(row.visits.all())
        for ref in row.application_references.select_related("application"):
            snapshot = ref.application.snapshot
            if _company_ids(snapshot) - {company.pk}:
                raise ReconciliationConflict("APPLICATION_COMPANY_CONFLICT")
        from django.db.models.functions import Trim

        if (
            models.CustomerContact.objects.filter(company=company)
            .annotate(name_key=Trim("name"))
            .filter(name_key=row.name.strip())
            .exclude(pk=row.pk)
            .exists()
        ):
            raise ReconciliationConflict("DUPLICATE_CONTACT")
    elif isinstance(row, models.AcceptanceApprovalGroup):
        related = [member.batch for member in row.members.select_related("batch")]
        if not related or any(resolved_company_id(member) is None for member in related):
            raise ReconciliationConflict("UNRESOLVED_GROUP_MEMBERS")
    elif isinstance(row, models.CustomerContactVisit):
        related = [row.contact]
    elif isinstance(row, models.AcceptanceBillingRequest):
        related = [row.batch]
    elif isinstance(row, models.AcceptanceBatch):
        related = [row.project]
    elif isinstance(row, models.SettlementInvoice):
        related = [
            row.billing_application
            if row.billing_application_id
            else row.group
            if row.group_id
            else row.project
        ]
    elif isinstance(row, models.ProjectInitiationRequest):
        if row.status != "APPROVED":
            raise ReconciliationConflict("APPLICATION_USE_WITHDRAW_EDIT")
        if (
            _company_ids(row.snapshot)
            | _company_ids(row.details)
            | _company_ids(row.inheritance_snapshot)
        ) - {company.pk}:
            raise ReconciliationConflict("APPLICATION_COMPANY_CONFLICT")
        related = [row.project] if row.project_id else []
    for other in related:
        current = resolved_company_id(other)
        if current is not None and current != company.pk:
            raise ReconciliationConflict("RELATED_COMPANY_CONFLICT")
    if isinstance(
        row,
        (
            models.AcceptanceBatch,
            models.AcceptanceBillingRequest,
            models.CustomerContactVisit,
            models.SettlementInvoice,
        ),
    ) and any(resolved_company_id(other) is None for other in related):
        raise ReconciliationConflict("UNRESOLVED_PARENT")


def _lock_inventory():
    # Offline maintenance operation: block concurrent DML while rechecking the entire
    # reference graph, including phantoms. Locks release after EACH item transaction.
    tables = sorted(
        {m._meta.db_table for m in SOURCES.values()}
        | {
            models.CustomerCompany._meta.db_table,
            models.CompanyHistoricalReview._meta.db_table,
            models.CompanyHistoricalAttribution._meta.db_table,
            models.CustomerSourceAlias._meta.db_table,
        }
    )
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '5s'")
        cursor.execute(
            "LOCK TABLE "
            + ", ".join(connection.ops.quote_name(table) for table in tables)
            + " IN SHARE ROW EXCLUSIVE MODE"
        )


def _validate(actor, item):
    reviewer = type(actor).objects.get(pk=item["reviewer_id"])
    _authorize(reviewer)
    if not item.get("reviewed_at") or parse_datetime(item["reviewed_at"]) is None:
        raise ReconciliationConflict("MISSING_REVIEW_TIME")
    if not item.get("evidence") or any(
        not evidence.get("reference")
        or len(evidence["reference"]) > 512
        or not re.fullmatch(r"[a-fA-F0-9]{64}", evidence.get("digest", ""))
        for evidence in item["evidence"]
    ):
        raise ReconciliationConflict("MISSING_EVIDENCE")
    row = SOURCES[item["model"]].objects.get(pk=item["id"])
    _authorize_source(actor, row)
    _authorize_source(reviewer, row)
    observed = _snapshot(row)
    if any(
        observed[key] != item.get(key)
        for key in ("digest", "record_digest", "original", "references", "version")
    ):
        raise ReconciliationConflict("STALE_SOURCE")
    target = models.Customer.objects.get(pk=item["target_customer_id"])
    if target.version != item["target_customer_version"]:
        raise ReconciliationConflict("STALE_TARGET")
    if models.CustomerSourceAlias.objects.filter(source=target).exists():
        raise ReconciliationConflict("TARGET_IS_RETIRED_ALIAS")
    from .customer_access import require_customer_operation

    require_customer_operation(actor, "edit_customer", require_view=True)
    require_customer_operation(reviewer, "edit_customer", require_view=True)
    action = item["action"]
    if action == "create_subject_from_source":
        from modules.iam.services import require_finance_fields, require_finance_workspace

        # Importing historical billing facts retains the finance gate for both reviewers.
        for person in (actor, reviewer):
            require_finance_fields(
                person,
                "customer",
                (
                    "customer_full_name",
                    "taxpayer_id",
                    "invoice_project_name",
                    "tax_classification_code",
                    "payment_terms_days",
                ),
                action="view",
                context=require_finance_workspace(person),
            )
        if (
            not isinstance(row, models.Customer)
            or not row.customer_full_name.strip()
            or not row.taxpayer_id.strip()
        ):
            raise ReconciliationConflict("INSUFFICIENT_SOURCE_IDENTITY")
        from ..customer_names import company_taxpayer_key

        if (
            models.CustomerCompany.objects.filter(pk=row.pk).exists()
            or models.CustomerCompany.objects.filter(company_code=row.customer_code).exists()
            or models.CustomerCompanyCodeReservation.objects.filter(pk=row.customer_code).exists()
        ):
            raise ReconciliationConflict("SOURCE_ID_OR_CODE_COLLISION")
        if (
            models.CustomerCompany.objects.annotate(tax_key=company_taxpayer_key("taxpayer_id"))
            .filter(tax_key=row.taxpayer_id.strip().upper())
            .exists()
        ):
            raise ReconciliationConflict("EXPLICIT_CANONICAL_REQUIRED")
        return row, target, None
    company = models.CustomerCompany.objects.select_related("customer").get(
        pk=item["target_company_id"]
    )
    if company.version != item["target_company_version"] or company.customer_id != target.pk:
        raise ReconciliationConflict("STALE_TARGET")
    if action == "retire_alias":
        if not isinstance(row, models.Customer) or row.pk == target.pk:
            raise ReconciliationConflict("INVALID_ALIAS")
        if models.CustomerSourceAlias.objects.filter(source=row).exists():
            raise ReconciliationConflict("ALREADY_RETIRED")
        if (
            row.projects.exists()
            or row.contacts.exists()
            or row.companies.exists()
            or models.ProjectRequirement.objects.filter(customer=row).exists()
        ):
            raise ReconciliationConflict("UNRESOLVED_CURRENT_BUSINESS")
        for model in (
            models.AcceptanceApprovalGroup,
            models.AcceptanceBillingRequest,
            models.BillingApplication,
        ):
            for history in model.objects.filter(customer=row):
                subject_id = resolved_company_id(history)
                if (
                    subject_id is None
                    or not models.CustomerCompany.objects.filter(
                        pk=subject_id, customer=target
                    ).exists()
                ):
                    raise ReconciliationConflict("UNRESOLVED_FINANCIAL_HISTORY")
        for invoice in models.SettlementInvoice.objects.filter(group__customer=row):
            subject_id = resolved_company_id(invoice)
            if (
                subject_id is None
                or not models.CustomerCompany.objects.filter(
                    pk=subject_id, customer=target
                ).exists()
            ):
                raise ReconciliationConflict("UNRESOLVED_FINANCIAL_HISTORY")
        for application in models.ProjectInitiationRequest.objects.exclude(
            status__in=["APPROVED", "WITHDRAWN", "CANCELLED"]
        ):
            if _contains_customer(application.snapshot, row.pk) or _contains_customer(
                application.details, row.pk
            ):
                raise ReconciliationConflict("UNRESOLVED_CURRENT_APPLICATION")
        return row, target, company
    if action != "attribute" or item["model"] in READ_ONLY:
        raise ReconciliationConflict("READ_ONLY_PROVENANCE")
    if isinstance(row, models.Project) and not _allowed(actor, "change_project_company"):
        raise PermissionDenied
    if isinstance(row, models.CustomerContact) and not _allowed(actor, "manage_customer_contacts"):
        raise PermissionDenied
    _check_company(row, company)
    return row, target, company


def _apply(row, target, company, item):
    if item["action"] == "create_subject_from_source":
        company = models.CustomerCompany.objects.create(
            company_id=row.pk,
            company_code=row.customer_code,
            customer=target,
            short_name=row.customer_name,
            full_name=row.customer_full_name,
            taxpayer_id=row.taxpayer_id,
            invoice_project_name=row.invoice_project_name,
            tax_classification_code=row.tax_classification_code,
            payment_terms_days=row.payment_terms_days,
            status=row.status,
        )
        models.CustomerCompany.objects.filter(pk=company.pk).update(created_at=row.created_at)
        models.CustomerCompanyCodeReservation.objects.create(code=row.customer_code)
        with connection.cursor() as cursor:
            table = models.CustomerCompany._meta.db_table
            column = models.CustomerCompany._meta.pk.column
            cursor.execute("SELECT pg_get_serial_sequence(%s, %s)", [table, column])
            sequence = cursor.fetchone()[0]
            cursor.execute("SELECT nextval(%s)", [sequence])
            allocated = cursor.fetchone()[0]
            cursor.execute(
                "SELECT setval(%s, GREATEST(%s, "
                "(SELECT MAX(company_id) FROM annotation_customer_company)), true)",
                [sequence, allocated],
            )
    elif isinstance(row, (models.Project, models.CustomerContact)):
        row.company = company
        row.customer = target
        row.version += 1
        row.save(update_fields=["company", "customer", "version", "updated_at"])
    return company


def _company_ids(value):
    if isinstance(value, dict):
        direct = {int(value["company_id"])} if str(value.get("company_id", "")).isdigit() else set()
        return direct | set().union(*(_company_ids(child) for child in value.values()))
    if isinstance(value, list):
        return set().union(*(_company_ids(child) for child in value))
    return set()


def _contains_customer(value, customer_id):
    if isinstance(value, dict):
        return str(value.get("customer_id", "")) == str(customer_id) or any(
            _contains_customer(child, customer_id) for child in value.values()
        )
    if isinstance(value, list):
        return any(_contains_customer(child, customer_id) for child in value)
    return False


def require_current_customer(customer_id):
    alias = models.CustomerSourceAlias.objects.filter(source_id=customer_id).first()
    if alias:
        from ninja.errors import HttpError

        raise HttpError(409, f"历史客户已归集，请选择统一客户 {alias.canonical_id}")


def _record_review(actor, manifest, item, digest, result, *, target=None, company=None):
    # Store the generated nonsensitive source projection, never arbitrary manifest extras.
    source = {
        key: item.get(key)
        for key in ("model", "id", "version", "original", "record_digest", "references", "digest")
    }
    return models.CompanyHistoricalReview.objects.create(
        batch_key=manifest["batch_key"],
        item_key=item["key"],
        manifest_digest=digest,
        source_model=item["model"],
        source_id=item["id"],
        source_snapshot=source,
        target_customer=target
        or models.Customer.objects.filter(pk=item.get("target_customer_id")).first(),
        target_company=company
        or models.CustomerCompany.objects.filter(pk=item.get("target_company_id")).first(),
        evidence=item.get("evidence", []),
        reviewer_id=item["reviewer_id"],
        executor=actor,
        reviewed_at=parse_datetime(item["reviewed_at"]),
        status=result["status"],
        reason=result.get("reason", ""),
        result=result,
    )


def reconcile_customer_companies(actor, manifest, *, apply=False):
    _authorize(actor)
    results = []
    for item in manifest["items"]:
        digest = _digest(item)
        result = {"key": item["key"], "model": item["model"], "id": item["id"]}
        try:
            with transaction.atomic():
                if apply:
                    from modules.organization.services import lock_structure_mutation

                    lock_structure_mutation()
                    _lock_inventory()
                    _authorize(actor)
                prior = (
                    models.CompanyHistoricalReview.objects.filter(
                        batch_key=manifest["batch_key"], item_key=item["key"]
                    )
                    .order_by("pk")
                    .first()
                )
                if prior and prior.manifest_digest != digest:
                    raise ReconciliationConflict("IDEMPOTENCY_CONFLICT")
                applied = models.CompanyHistoricalReview.objects.filter(
                    batch_key=manifest["batch_key"], item_key=item["key"], status="APPLIED"
                ).first()
                if applied:
                    _authorize_source(actor, SOURCES[item["model"]].objects.get(pk=item["id"]))
                    if apply:
                        record_business_operation(
                            actor=actor,
                            action="company.history_replayed",
                            object_type="company_history",
                            object_id=applied.pk,
                            after={"digest": digest, "status": "APPLIED"},
                        )
                    results.append(applied.result)
                    continue
                row, target, company = _validate(actor, item)
                result |= {"status": "READY", "reason": ""}
                if apply:
                    baseline = _invariants()
                    company = _apply(row, target, company, item)
                    if baseline != _invariants():
                        raise ReconciliationConflict("BUSINESS_INVARIANT_CHANGED")
                    result |= {"status": "APPLIED", "company_id": company.pk}
                    review = _record_review(
                        actor, manifest, item, digest, result, target=target, company=company
                    )
                    if item["action"] == "retire_alias":
                        models.CustomerSourceAlias.objects.create(
                            source=row, canonical=target, review=review
                        )
                    else:
                        models.CompanyHistoricalAttribution.objects.create(
                            source_model=item["model"],
                            source_id=item["id"],
                            company=company,
                            company_snapshot=basic_company_snapshot(company),
                            review=review,
                        )
                    record_business_operation(
                        actor=actor,
                        action="company.history_applied",
                        object_type="company_history",
                        object_id=review.pk,
                        after={
                            "source_model": item["model"],
                            "source_id": item["id"],
                            "company_id": company.pk,
                            "digest": digest,
                        },
                    )
        except PermissionDenied:
            result |= {"status": "PENDING", "reason": "NOT_AUTHORIZED"}
        except (
            ReconciliationConflict,
            IntegrityError,
            ObjectDoesNotExist,
            OperationalError,
        ) as error:
            result |= {
                "status": "PENDING",
                "reason": str(error)
                if isinstance(error, ReconciliationConflict)
                else "CONCURRENT_OR_UNIQUE_CONFLICT",
            }
            if (
                apply
                and result["reason"] != "IDEMPOTENCY_CONFLICT"
                and item.get("reviewed_at")
                and parse_datetime(item["reviewed_at"])
            ):
                with transaction.atomic():
                    reviewer = type(actor).objects.get(pk=item["reviewer_id"])
                    _authorize(reviewer)
                    review = _record_review(actor, manifest, item, digest, result)
                    record_business_operation(
                        actor=actor,
                        action="company.history_pending",
                        object_type="company_history",
                        object_id=review.pk,
                        after={
                            "source_model": item["model"],
                            "source_id": item["id"],
                            "digest": digest,
                            "status": "PENDING",
                        },
                        reason=result["reason"],
                    )
        results.append(result)
    return {"apply": apply, "items": results}


def attributed_company_filter(model, company, *, prefix=""):
    from django.db.models import Q

    attributed = models.CompanyHistoricalAttribution.objects.filter(
        source_model=model._meta.model_name, company=company, review__status="APPLIED"
    ).values("source_id")
    return Q(**{prefix + "company": company}) | (
        Q(**{prefix + "company__isnull": True}) & Q(**{prefix + "pk__in": attributed})
    )


def historical_company_display(record, *, facts=None):
    original = getattr(record, "company_snapshot", {})
    if record.company_id is not None:
        return record.company_id, original
    attribution = facts.attribution(record) if facts is not None else resolved_attribution(record)
    if attribution:
        return attribution.company_id, attribution.company_snapshot | original
    return None, original
