"""Fresh, scoped identity display; directory import keeps its original selector."""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Case, CharField, Count, Exists, F, OuterRef, Q, Subquery, Value, When
from django.db.models.fields.json import KeyTextTransform, KeyTransform
from django.db.models.functions import Cast, Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr.models import Person
from modules.iam import services as iam
from modules.iam.types import OrganizationObjectScope
from modules.organization.models import Organization

from ..feishu.apps import business_app, login_app
from ..models import FeishuPersonMapping, FeishuSyncConfig, PersonIdentityLinkItem

LINK_STATES = frozenset({"UNLINKED", "LINKED", "REVIEW_REQUIRED", "CONFIG_UNAVAILABLE"})


def verified_hr_account_person_ids(person_ids):
    """Read account associations for a caller's already-authorized HR objects."""
    return set(
        FeishuPersonMapping.objects.filter(
            person_id__in=person_ids,
            app_id=business_app("hr").app_id,
            tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
            tenant__status="ACTIVE",
            employee_no_snapshot=F("person__employee_no"),
        )
        .exclude(employee_no_snapshot="")
        .exclude(user_id="")
        .exclude(user_id__isnull=True)
        .values("person_id")
        .annotate(mapping_count=Count("pk"))
        .filter(mapping_count=1)
        .values_list("person_id", flat=True)
    )


def person_link_configs():
    """Explicit server profiles only; ambiguous companies/tenants fail closed."""
    companies = list(Organization.objects.filter(organization_type="COMPANY")[:2])
    apps = {"login": login_app(), "hr": business_app("hr")}
    selected = dict.fromkeys(apps)
    if len(companies) != 1:
        return selected
    company = companies[0]
    if company.status != "ACTIVE" or company.parent_id or company.company_id:
        return selected
    configs = list(
        FeishuSyncConfig.objects.filter(
            app_id__in=[app.app_id for app in apps.values() if app.app_id],
            tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
            tenant__status="ACTIVE",
            company=company,
            read_enabled=True,
        ).select_related("tenant")
    )
    for profile, app in apps.items():
        matches = [config for config in configs if config.app_id == app.app_id]
        if app.app_id and len(matches) == 1:
            selected[profile] = matches[0]
    return selected


def _scope(context, code):
    return context["object_scopes"].get(code, OrganizationObjectScope())


def _read_context(actor):
    iam.require_sync_operation(actor, "integration.view_sync")
    context = iam.business_authorization_summary(actor, granular=True)
    if context["scopes"]["hr.view_people"] == "none":
        raise PermissionDenied
    people = Person.objects.all()
    for code in ("hr.view_people", "integration.view_sync"):
        people = people.filter(_scope(context, code).people_filter())
    return context, people


def _receipt_rows(profile, config):
    """Only committed receipts matching the current mapping and local identity count."""
    rows = PersonIdentityLinkItem.objects.filter(
        person_id=OuterRef("person_id"),
        execution_status__in=["APPLIED", "UNCHANGED"],
        executed_at__isnull=False,
        executed_at__lte=timezone.now(),
        checked_at__isnull=False,
        checked_at__lte=F("executed_at"),
    ).filter(executed_at__lte=F("batch__expires_at"))
    fields = dict(
        mapping_id="pk",
        mapping_version="version",
        app_id="app_id",
        tenant_id="tenant_id",
        open_id="open_id",
        user_id="user_id",
        union_id="union_id",
        employee_no="person__employee_no",
        name="person__name",
        company_id="person__company_id",
        person_type="person__person_type",
    )
    for key, field in fields.items():
        alias = "receipt_" + key
        rows = rows.annotate(
            **{
                alias: Coalesce(
                    KeyTextTransform(key, KeyTransform(profile, "execution_receipt")),
                    Value(""),
                    output_field=CharField(),
                )
            }
        )
        rows = rows.filter(**{alias: Coalesce(Cast(OuterRef(field), CharField()), Value(""))})
    rows = rows.filter(receipt_employee_no=OuterRef("employee_no_snapshot"))
    rows = rows.filter(**{f"execution_receipt__{profile}__config_id": config.pk})
    return rows.order_by("-executed_at", "-pk")


def _annotate_states(people, configs):
    for profile, config in configs.items():
        if config is None:
            state = Value("CONFIG_UNAVAILABLE", output_field=CharField())
        else:
            mappings = FeishuPersonMapping.objects.filter(
                person_id=OuterRef("pk"),
                app_id=config.app_id,
                tenant_id=config.tenant_id,
            )
            verified = mappings.annotate(has_receipt=Exists(_receipt_rows(profile, config))).filter(
                has_receipt=True
            )
            state = Case(
                When(
                    ~Q(company_id=config.company_id) | Q(company_id__isnull=True),
                    then=Value("CONFIG_UNAVAILABLE"),
                ),
                When(Exists(verified), then=Value("LINKED")),
                When(Exists(mappings), then=Value("REVIEW_REQUIRED")),
                default=Value("UNLINKED"),
                output_field=CharField(),
            )
        people = people.annotate(**{f"{profile}_link_state": state})
    return people


def _items(actor, people, context, configs):
    from modules.hr import services as hr

    ids = [person.pk for person in people]
    projection = {row["person_id"]: row for row in hr.people_projection(actor, ids)}
    # A scope reduction between the two public reads must not expose partial counts.
    fresh_context, fresh_people = _read_context(actor)
    if set(projection) != set(ids) or set(
        fresh_people.filter(pk__in=ids).values_list("pk", flat=True)
    ) != set(ids):
        raise PermissionDenied
    context = fresh_context
    states = iam.person_login_states(actor, ids)
    allowed = {
        code: set(
            Person.objects.filter(
                _scope(context, code).people_filter(),
                pk__in=ids,
            ).values_list("pk", flat=True)
        )
        for code in ("integration.preview_sync", "integration.manage_mapping", "hr.edit_person")
    }
    mappings = {}
    for profile, config in configs.items():
        if config is None:
            continue
        rows = FeishuPersonMapping.objects.filter(
            app_id=config.app_id, tenant_id=config.tenant_id, person_id__in=ids
        ).annotate(verified_at=Subquery(_receipt_rows(profile, config).values("executed_at")[:1]))
        for mapping in rows:
            mappings[(profile, mapping.person_id)] = mapping
    result = []
    for person in people:
        links = {}
        manager = person.pk in allowed["integration.manage_mapping"]
        for profile, config in configs.items():
            state = getattr(person, f"{profile}_link_state")
            link = dict(
                state=state,
                verified_at=None,
                reason={
                    "CONFIG_UNAVAILABLE": "配置或公司归属不可用",
                    "REVIEW_REQUIRED": "既有映射缺少可靠核验证据，请重新核验",
                    "UNLINKED": "尚未关联",
                    "LINKED": "",
                }[state],
            )
            mapping = mappings.get((profile, person.pk)) if config else None
            if mapping and state == "LINKED":
                link["verified_at"] = mapping.verified_at.isoformat()
            if mapping and state == "REVIEW_REQUIRED":
                if mapping.employee_no_snapshot != person.employee_no:
                    link["reason"] = "映射工号与当前人员工号不一致，请人工核实"
                elif person.person_type != "INTERNAL":
                    link["reason"] = "人员类型与映射要求不一致，请人工核实"
            if mapping and manager and state != "CONFIG_UNAVAILABLE":
                link["technical"] = dict(
                    mapping_id=mapping.pk,
                    app_id=mapping.app_id,
                    open_id=mapping.open_id,
                    user_id=mapping.user_id,
                    union_id=mapping.union_id,
                    version=mapping.version,
                )
            links[profile] = link
        available = any(link["state"] != "CONFIG_UNAVAILABLE" for link in links.values())
        preview = person.pk in allowed["integration.preview_sync"] and available
        result.append(
            dict(
                person_id=person.pk,
                person=projection[person.pk],
                name=person.name,
                employee_no=person.employee_no,
                company_id=person.company_id,
                links=links,
                login_access=states[person.pk],
                can_preview=preview,
                can_confirm=preview and manager and person.pk in allowed["hr.edit_person"],
            )
        )
    return result


def person_link_status(actor, person_id: int) -> dict:
    context, people = _read_context(actor)
    configs = person_link_configs()
    person = get_object_or_404(_annotate_states(people, configs), pk=person_id)
    return _items(actor, [person], context, configs)[0]


def person_link_people(actor, *, q="", login_state="", hr_state="", offset=0, limit=20) -> dict:
    context, people = _read_context(actor)
    if (
        not isinstance(q, str)
        or len(q) > 128
        or not isinstance(login_state, str)
        or login_state not in LINK_STATES | {""}
        or not isinstance(hr_state, str)
        or hr_state not in LINK_STATES | {""}
        or type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise HttpError(422, "人员筛选或分页参数不合法")
    configs = person_link_configs()
    people = _annotate_states(people, configs).filter(
        Q(name__icontains=q.strip()) | Q(employee_no__icontains=q.strip())
    )
    for profile, state in (("login", login_state), ("hr", hr_state)):
        if state:
            people = people.filter(**{f"{profile}_link_state": state})
    count = people.count()
    page = list(people.order_by("pk")[offset : offset + limit])
    return dict(count=count, items=_items(actor, page, context, configs))
