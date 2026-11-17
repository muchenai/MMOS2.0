"""Company guards shared by acceptance and invoice entry points."""

from ninja.errors import HttpError

from .customer_companies import basic_company_snapshot, company_for_customer


class CompanyReadFacts:
    """Reviewed company attribution for one read, including explicit missing results."""

    def __init__(self, records):
        from django.db.models import Q

        from ..models import CompanyHistoricalAttribution

        sources = {}
        for record in records:
            if record.company_id is None:
                sources.setdefault(record._meta.model_name, set()).add(record.pk)
        query = Q(pk__in=[])
        for model_name, ids in sources.items():
            query |= Q(source_model=model_name, source_id__in=ids)
        self.attributions = {
            (row.source_model, row.source_id): row
            for row in CompanyHistoricalAttribution.objects.filter(query, review__status="APPLIED")
            .select_related("company__customer")
            .order_by("pk")
        }

    def attribution(self, record):
        if record.company_id is not None:
            return None
        return self.attributions.get((record._meta.model_name, record.pk))

    def resolve(self, record):
        if record.company_id is not None:
            return record.company, record.company_snapshot
        attribution = self.attribution(record)
        return (attribution.company, attribution.company_snapshot) if attribution else (None, {})


class CompanySubjectConflict(HttpError):
    def __init__(self, message="历史公司主体归属待核对，请财务完成来源核对后重试"):
        super().__init__(409, message)


def project_company(project):
    if project.company_id is None:
        raise HttpError(409, "请财务或客户增长与战略解决方案部先补齐项目公司主体")
    return company_for_customer(project.customer_id, project.company_id, lock=True)


def require_frozen_company(record, project=None):
    if record.company_id is None:
        from .company_history import resolved_attribution

        attribution = resolved_attribution(record)
        if attribution is None:
            raise CompanySubjectConflict()
        company = company_for_customer(
            attribution.company_snapshot.get("customer_id"), attribution.company_id, lock=True
        )
        if project is not None and (
            project.company_id != company.pk or project.customer_id != company.customer_id
        ):
            raise CompanySubjectConflict()
        return company
    if record.company_snapshot.get("company_id") != record.company_id:
        raise CompanySubjectConflict()
    company = company_for_customer(
        record.company_snapshot.get("customer_id"), record.company_id, lock=True
    )
    if project is not None and (
        project.company_id != company.pk or project.customer_id != company.customer_id
    ):
        raise CompanySubjectConflict("验收公司主体与项目当前归属冲突，请先按业务更正规则处理")
    return company


def freeze_company(batch):
    """Preserve an optional source reference without blocking acceptance."""
    if batch.company_id is not None:
        return batch.company
    company = batch.project.company
    if company is not None:
        batch.company = company
        batch.company_snapshot = basic_company_snapshot(company)
    return company


def billing_company_values(company):
    return {
        "customer_full_name": company.full_name if company else "",
        "taxpayer_id": company.taxpayer_id if company else "",
        "invoice_project_name": company.invoice_project_name if company else "",
        "tax_classification_code": company.tax_classification_code if company else "",
    }


def require_invoice_company(record, project=None):
    company = require_frozen_company(record, project)
    if company.status != "ACTIVE":
        raise HttpError(409, "公司主体已停用，不能再生成新的开票业务")
    return company


def resolved_company_facts(record, *, facts=None):
    """Display reviewed attribution without rewriting original approval evidence."""
    from .company_history import resolved_attribution

    if facts is not None:
        return facts.resolve(record)
    if record.company_id is not None:
        return record.company, record.company_snapshot
    attribution = resolved_attribution(record)
    return (attribution.company, attribution.company_snapshot) if attribution else (None, {})


def require_billing_company(request, *, expected_company=None):
    """Validate the whole billing relation before reuse or financial mutation."""
    from .company_history import resolved_attribution

    batch = request.batch
    if request.project_id != batch.project_id:
        raise CompanySubjectConflict()
    company = require_frozen_company(request, batch.project)
    if require_frozen_company(batch, batch.project).pk != company.pk:
        raise CompanySubjectConflict()
    if expected_company is not None and company.pk != expected_company.pk:
        raise CompanySubjectConflict()
    if request.customer_id != company.customer_id and resolved_attribution(request) is None:
        raise CompanySubjectConflict()
    member = getattr(batch, "approval_group_member", None)
    if member is not None:
        if require_frozen_company(member.group).pk != company.pk:
            raise CompanySubjectConflict()
        if member.snapshot.get("project_id") != request.project_id:
            raise CompanySubjectConflict()
    return company
