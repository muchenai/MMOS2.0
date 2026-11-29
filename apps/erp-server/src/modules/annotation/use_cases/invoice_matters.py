"""Read-only union of invoice instructions and historical, unreserved work.

Identity, search, status, ordering and pagination are evaluated by PostgreSQL.
Only open applications need the existing snapshot comparison before filtering;
their facts are read in bounded chunks, never serialized as full history DTOs.
"""

from decimal import Decimal
from itertools import islice

from django.db import connection
from django.db.models import (
    BigIntegerField,
    Case,
    CharField,
    F,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.expressions import RawSQL
from django.db.models.functions import Coalesce
from ninja.errors import HttpError

from modules.iam.services import require_finance_workspace

from ..models import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
    AcceptanceBillingRequest,
    BillingApplication,
    BillingApplicationMember,
)
from ..models.settlement import InvoiceAllocation
from .acceptance_company import CompanyReadFacts, resolved_company_facts
from .acceptance_groups import scoped_group_rows
from .access import visible_projects
from .billing_applications import (
    application_member_rows,
    application_snapshots_current,
    member_company_records,
)
from .finance_projection import FinanceProjection, project_projection, require_search
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_rows
from .settlements import _actor

ZERO = Decimal("0.00")
SEARCH_FIELDS = ("project_name", "project_code", "acceptance_no", "customer_name")
STATUSES = {"PENDING", "PROCESSING", "COMPLETED", "NEEDS_INFO", "CANCELLED"}


def _category(state="_state"):
    return Case(
        When(
            **{f"{state}__in": ["COMPLETED", "INVOICED", "COMPLETED_ZERO"]}, then=Value("COMPLETED")
        ),
        When(**{f"{state}__in": ["RETURNED", "NEEDS_RECONFIRMATION"]}, then=Value("NEEDS_INFO")),
        When(**{state: "CANCELLED"}, then=Value("CANCELLED")),
        When(
            **{f"{state}__in": ["TO_ARRANGE", "PARTIAL", "ADJUSTMENT_PENDING", "HANDOFF_PENDING"]},
            then=Value("PROCESSING"),
        ),
        default=Value("PENDING"),
        output_field=CharField(),
    )


def _requests(projects):
    allocated = (
        InvoiceAllocation.objects.filter(batch_id=OuterRef("batch_id"), invoice__status="ISSUED")
        .order_by()
        .values("batch_id")
        .annotate(total=Sum("amount"))
        .values("total")
    )
    return (
        AcceptanceBillingRequest.objects.filter(project__in=projects)
        .annotate(
            _invoiced=Coalesce(Subquery(allocated), Value(ZERO)),
            _target=Coalesce("current_target_amount", "amount"),
        )
        .annotate(
            _state=Case(
                When(_invoiced__gt=F("_target"), then=Value("ADJUSTMENT_PENDING")),
                When(status="COMPLETED", _target=0, then=Value("COMPLETED_ZERO")),
                When(_target__gt=0, _invoiced=F("_target"), then=Value("COMPLETED")),
                When(_invoiced__gt=0, then=Value("PARTIAL")),
                When(
                    source_event__after__billing_application_required=True, then=Value("TO_ARRANGE")
                ),
                default=Value("PENDING"),
                output_field=CharField(),
            )
        )
    )


def _stale_application_ids(rows):
    """Bound the expensive current-snapshot check to outstanding instructions."""
    ids = (
        rows.filter(status="SUBMITTED")
        .order_by("pk")
        .values_list("pk", flat=True)
        .iterator(chunk_size=100)
    )
    stale = []
    while chunk := list(islice(ids, 100)):
        applications = list(
            BillingApplication.objects.filter(pk__in=chunk).select_related("company", "customer")
        )
        members = list(
            application_member_rows(
                BillingApplicationMember.objects.filter(application_id__in=chunk)
            )
        )
        by_application = {}
        for member in members:
            by_application.setdefault(member.application_id, []).append(member)
        allocated = dict(
            InvoiceAllocation.objects.filter(
                batch_id__in=[member.batch_id for member in members], invoice__status="ISSUED"
            )
            .values("batch_id")
            .annotate(total=Sum("amount"))
            .values_list("batch_id", "total")
        )
        company_facts = CompanyReadFacts([*applications, *member_company_records(members)])
        for application in applications:
            if not application_snapshots_current(
                application,
                by_application.get(application.pk, []),
                application.customer,
                allocated=allocated,
                company_facts=company_facts,
            ):
                stale.append(application.pk)
    return stale


def _sources(actor, authorization, *, project_id, search):
    projects = (
        operation_rows(
            actor,
            visible_projects(actor, authorization=authorization),
            "annotation.view_settlement_invoice",
            "pm_id",
            authorization=authorization,
        )
        .order_by()
        .values("pk")
    )
    request_facts = _requests(
        RawSQL("SELECT matter_project_id FROM matter_projects", (), output_field=BigIntegerField())
    )
    request_table = connection.ops.quote_name(AcceptanceBillingRequest._meta.db_table)
    requests = AcceptanceBillingRequest.objects.filter(
        pk__in=RawSQL(
            "SELECT request_id FROM matter_request_facts", (), output_field=BigIntegerField()
        )
    ).annotate(
        _state=RawSQL(
            f"(SELECT source_state FROM matter_request_facts WHERE request_id={request_table}.id)",
            (),
            output_field=CharField(),
        )
    )
    inaccessible = BillingApplicationMember.objects.exclude(batch__project__in=projects).values(
        "application_id"
    )
    # A newer instruction supersedes only its own batches. A split return must
    # retain the rest of the old instruction until PMO has arranged those too.
    latest = (
        BillingApplicationMember.objects.filter(batch_id=OuterRef("batch_id"))
        .order_by("-application_id")
        .values("application_id")[:1]
    )
    current_members = BillingApplicationMember.objects.annotate(_latest=Subquery(latest)).filter(
        application_id=F("_latest")
    )
    applications = BillingApplication.objects.exclude(pk__in=inaccessible).filter(
        pk__in=current_members.values("application_id")
    )
    if project_id is not None:
        applications = applications.filter(
            pk__in=current_members.filter(batch__project_id=project_id).values("application_id")
        )
    if search:
        applications = applications.filter(
            pk__in=current_members.filter(_member_search("snapshot__", search)).values(
                "application_id"
            )
        )
    applications = applications.distinct()
    stale = _stale_application_ids(applications)
    applications = applications.annotate(
        _state=Case(
            When(pk__in=stale, then=Value("NEEDS_RECONFIRMATION")),
            default=F("status"),
            output_field=CharField(),
        )
    )
    # Completed instructions do not consume a newly increased target. Its old
    # invoice remains reachable in history while the remainder stays actionable.
    extra = _requests(projects).exclude(_target=F("_invoiced")).values("batch_id")
    covered = (
        current_members.exclude(
            Q(application__status__in=["INVOICED", "COMPLETED_ZERO"]) & Q(batch_id__in=extra)
        )
        .order_by()
        .values("batch_id")
    )
    remaining = requests.exclude(
        batch_id__in=RawSQL(
            "SELECT matter_batch_id FROM matter_covered", (), output_field=BigIntegerField()
        )
    )
    group_table = connection.ops.quote_name(AcceptanceApprovalGroup._meta.db_table)
    groups = (
        scoped_group_rows(actor, finance=True)
        .filter(
            pk__in=RawSQL(
                "SELECT group_id FROM matter_group_states", (), output_field=BigIntegerField()
            )
        )
        .annotate(
            _state=RawSQL(
                f"(SELECT source_state FROM matter_group_states WHERE group_id={group_table}.id)",
                (),
                output_field=CharField(),
            )
        )
    )
    if project_id is not None:
        remaining = remaining.filter(project_id=project_id)
        groups = groups.filter(
            Q(members__batch__billing_request__in=remaining)
            | Q(members__batch__billing_request__isnull=True, members__batch__project_id=project_id)
        )
    if search:
        matching = remaining.filter(_member_search("", search))
        groups = groups.filter(
            Q(members__batch__billing_request__in=matching)
            | (
                Q(members__batch__billing_request__isnull=True)
                & _member_search("members__snapshot__", search)
            )
        )
        remaining = matching
    singles = remaining.filter(batch__approval_group_member__isnull=True)
    project_sql, project_params = projects.query.sql_with_params()
    covered_sql, covered_params = covered.query.sql_with_params()
    facts_sql, facts_params = (
        request_facts.order_by()
        .values("pk", "batch_id", "_state", "_target")
        .query.sql_with_params()
    )
    member_table = connection.ops.quote_name(AcceptanceApprovalMember._meta.db_table)
    cte = (
        f"WITH matter_projects(matter_project_id) AS MATERIALIZED ({project_sql}), "
        f"matter_covered(matter_batch_id) AS MATERIALIZED ({covered_sql}), "
        "matter_request_facts(request_id, batch_id, source_state, target_amount) AS MATERIALIZED "
        f"({facts_sql}), matter_group_states AS MATERIALIZED ("
        "SELECT m.group_id, CASE "
        "WHEN bool_or(r.request_id IS NULL) THEN 'HANDOFF_PENDING' "
        "WHEN bool_or(r.source_state='ADJUSTMENT_PENDING') THEN 'ADJUSTMENT_PENDING' "
        "WHEN bool_or(r.source_state='PARTIAL') OR (bool_or(r.source_state='COMPLETED') "
        "AND bool_or(r.source_state IN ('PENDING','TO_ARRANGE'))) THEN 'PARTIAL' "
        "WHEN bool_or(r.source_state='TO_ARRANGE') THEN 'TO_ARRANGE' "
        "WHEN bool_or(r.source_state='PENDING') THEN 'PENDING' "
        "WHEN bool_or(r.target_amount>0) THEN 'COMPLETED' "
        "ELSE 'COMPLETED_ZERO' END AS source_state "
        f"FROM {member_table} m LEFT JOIN matter_request_facts r ON r.batch_id=m.batch_id "
        "WHERE NOT EXISTS (SELECT 1 FROM matter_covered c WHERE c.matter_batch_id=m.batch_id) "
        "GROUP BY m.group_id) "
    )
    return (
        applications,
        singles,
        groups.distinct(),
        covered,
        (cte, (*project_params, *covered_params, *facts_params)),
    )


def _member_search(prefix, term):
    query = Q()
    for field in SEARCH_FIELDS:
        query |= Q(**{prefix + field + "__icontains": term})
    return query


def _index(rows, source, date_field, status):
    rows = rows.annotate(_category=_category())
    if status:
        rows = rows.filter(_category=status)
    return (
        rows.order_by()
        .annotate(_source=Value(source), _at=F(date_field))
        .values("_source", "pk", "_at", "_state", "_category")
    )


def _request_member(request):
    return {
        "batch_id": request.batch_id,
        "project_id": request.project_id,
        **{field: getattr(request, field) for field in SEARCH_FIELDS},
        "amount": request.amount,
        "current_target_amount": request.current_target_amount
        if request.current_target_amount is not None
        else request.amount,
    }


def _matter(index, covered):
    source, pk = index["_source"], index["pk"]
    if source == "APPLICATION":
        row = BillingApplication.objects.select_related("company").get(pk=pk)
        latest = (
            BillingApplicationMember.objects.filter(batch_id=OuterRef("batch_id"))
            .order_by("-application_id")
            .values("application_id")[:1]
        )
        current = list(
            row.members.annotate(_latest=Subquery(latest)).filter(application_id=F("_latest"))
        )
        members = [{**member.snapshot, "batch_id": member.batch_id} for member in current]
        amount = sum((member.target_amount for member in current), ZERO)
        target = f"/finance/billing-applications/{pk}"
    elif source == "REQUEST":
        row = AcceptanceBillingRequest.objects.select_related("company").get(pk=pk)
        members = [_request_member(row)]
        amount = members[0]["current_target_amount"]
        target = f"/invoices/requests/{pk}"
    else:
        row = AcceptanceApprovalGroup.objects.select_related("company").get(pk=pk)
        group_members = (
            row.members.select_related("batch__billing_request")
            .exclude(batch_id__in=covered)
            .order_by("batch_id")
        )
        members = []
        for member in group_members:
            request = getattr(member.batch, "billing_request", None)
            members.append(
                _request_member(request)
                if request
                else {
                    **member.snapshot,
                    "batch_id": member.batch_id,
                    "current_target_amount": member.amount,
                }
            )
        amount = sum((member["current_target_amount"] for member in members), ZERO)
        target = f"/finance-groups/{pk}"
    company, snapshot = resolved_company_facts(row)
    return {
        "key": f"{source}:{pk}",
        "source_type": source,
        "source_id": pk,
        "target_url": target,
        "status": index["_category"],
        "source_status": index["_state"],
        "customer_name": members[0]["customer_name"],
        "company_id": company.pk if company else None,
        "company_snapshot": snapshot,
        "total_amount": amount,
        "created_at": index["_at"],
        "members": members,
    }


def invoice_matters(
    actor, *, project_id=None, search="", status=None, offset=0, limit=50, project_read=False
):
    actor = _actor(actor)
    if offset < 0 or not 1 <= limit <= 100 or status is not None and status not in STATUSES:
        raise HttpError(422, "开票事项查询参数不合法")
    if project_read:
        from .project_finance_reads import _project

        actor, authorization = _project(actor, project_id, "annotation.view_settlement_invoice")
        context = None
    else:
        context = require_finance_workspace(actor)
        authorization = ProjectReadAuthorization(actor)
        if search.strip():
            require_search(actor, "invoice", SEARCH_FIELDS, context=context)
        if status:
            require_search(actor, "invoice", ("status", "amount"), context=context)
    applications, requests, groups, covered, (cte, cte_params) = _sources(
        actor, authorization, project_id=project_id, search=search.strip()
    )
    index = (
        _index(applications, "APPLICATION", "submitted_at", status)
        .union(
            _index(requests, "REQUEST", "created_at", status),
            _index(groups, "GROUP", "approved_at", status),
            all=True,
        )
        .order_by("-_at", "_source", "-pk")
    )
    # The same parameterized ORM union drives count and page. CTEs prevent the
    # correlated group-state expressions from repeatedly expanding scope and
    # reservation trees, without loading every historic id into Python.
    count_sql, count_params = index.order_by().query.sql_with_params()
    page_sql, page_params = index[offset : offset + limit].query.sql_with_params()
    with connection.cursor() as cursor:
        cursor.execute(
            cte + f"SELECT COUNT(*) FROM ({count_sql}) matter_count", (*cte_params, *count_params)
        )
        count = cursor.fetchone()[0]
        cursor.execute(cte + page_sql, (*cte_params, *page_params))
        keys = [column[0] for column in cursor.description]
        page = [dict(zip(keys, row, strict=True)) for row in cursor.fetchall()]
    raw = [_matter(row, covered) for row in page]
    projection = (
        None if project_read else FinanceProjection(actor, context=context, value={"items": raw})
    )
    items = []
    for row in raw:
        result = (
            project_projection(row, actor=actor)
            if project_read
            else projection.row("invoice", row, aliases={"source_status": "status"})
        )
        readable = project_read or all(
            result["field_access"][key]["read"] == "full" for key in SEARCH_FIELDS[:3]
        )
        if not project_read and result["field_access"]["amount"]["read"] != "full":
            result["status"] = result["source_status"] = None
        target = row["target_url"] if readable else None
        if project_read:
            segment = {"APPLICATION": "applications", "REQUEST": "requests", "GROUP": "groups"}[
                row["source_type"]
            ]
            target = f"/projects/{project_id}/finance/{segment}/{row['source_id']}"
            result["source_status"] = row["source_status"]
        result.update(
            key=row["key"],
            source_type=row["source_type"],
            source_id=row["source_id"],
            target_url=target,
        )
        items.append(result)
    owners = (
        (None,)
        if project_id is None
        else tuple(
            visible_projects(actor, authorization=authorization)
            .filter(pk=project_id)
            .values_list("pm_id", flat=True)
        )
    )
    return {
        "count": count,
        "items": items,
        "field_access": {} if project_read else projection.access("invoice", owners),
    }


def _member_facts(source, ids, covered):
    """(matter id, current target, owner) per member, as ``_matter`` reads them."""
    if source == "APPLICATION":
        latest = (
            BillingApplicationMember.objects.filter(batch_id=OuterRef("batch_id"))
            .order_by("-application_id")
            .values("application_id")[:1]
        )
        return (
            BillingApplicationMember.objects.filter(application_id__in=ids)
            .annotate(_latest=Subquery(latest))
            .filter(application_id=F("_latest"))
            .values_list("application_id", "target_amount", "batch__project__pm_id")
        )
    if source == "REQUEST":
        return (
            AcceptanceBillingRequest.objects.filter(pk__in=ids)
            .annotate(_target=Coalesce("current_target_amount", "amount"))
            .values_list("pk", "_target", "batch__project__pm_id")
        )
    return (
        AcceptanceApprovalMember.objects.filter(group_id__in=ids)
        .exclude(batch_id__in=covered)
        .annotate(
            _target=Coalesce(
                "batch__billing_request__current_target_amount",
                "batch__billing_request__amount",
                "amount",
            )
        )
        .values_list("group_id", "_target", "batch__project__pm_id")
    )


def pending_matter_totals(actor, authorization, *, chunk=1000):
    """待开票 amounts keyed by each matter's member owners, plus the owners of every matter.

    The matters and amounts are those ``invoice_matters(status="PENDING")`` lists, read
    per source in set queries instead of one detail read per matter. The owners span all
    listed matters whatever their state, so a partial total never reveals a status.
    """
    applications, requests, groups, covered, (cte, cte_params) = _sources(
        actor, authorization, project_id=None, search=""
    )
    index = _index(applications, "APPLICATION", "submitted_at", None).union(
        _index(requests, "REQUEST", "created_at", None),
        _index(groups, "GROUP", "approved_at", None),
        all=True,
    )
    sql, params = index.order_by().query.sql_with_params()
    ids, pending = {"APPLICATION": [], "REQUEST": [], "GROUP": []}, set()
    with connection.cursor() as cursor:
        cursor.execute(cte + sql, (*cte_params, *params))
        keys = [column[0] for column in cursor.description]
        for values in cursor.fetchall():
            row = dict(zip(keys, values, strict=True))
            ids[row["_source"]].append(row["pk"])
            if row["_category"] == "PENDING":
                pending.add((row["_source"], row["pk"]))
    matters = {}
    for source, source_ids in ids.items():
        for start in range(0, len(source_ids), chunk):
            for pk, amount, owner in _member_facts(
                source, source_ids[start : start + chunk], covered
            ):
                entry = matters.setdefault((source, pk), [ZERO, set()])
                entry[0] += amount
                entry[1].add(owner)
    totals, owners = {}, set()
    for key, (amount, members) in matters.items():
        owners.update(members)
        if key in pending:
            members = frozenset(members)
            totals[members] = totals.get(members, ZERO) + amount
    return totals, owners
