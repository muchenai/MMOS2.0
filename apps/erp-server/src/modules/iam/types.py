"""公开的单次读取范围；不能保存为后续写入或 Worker 的授权凭据。"""

from dataclasses import dataclass

from django.db.models import Q


@dataclass(frozen=True)
class OrganizationReadScope:
    company_id: int | None = None
    allow_all: bool = False
    allow_departments: frozenset[int] = frozenset()
    allow_people: frozenset[int] = frozenset()
    deny_all: bool = False
    deny_departments: frozenset[int] = frozenset()
    deny_people: frozenset[int] = frozenset()

    @property
    def has_grant(self):
        return not self.deny_all and bool(
            self.allow_all or self.allow_departments or self.allow_people
        )

    def people_filter(self):
        if not self.has_grant:
            return Q(pk__in=[])
        allowed = (
            Q()
            if self.allow_all
            else (
                Q(pk__in=self.allow_people)
                | Q(company_id=self.company_id, organization_id__in=self.allow_departments)
            )
        )
        denied = Q(pk__in=self.deny_people) | Q(
            company_id=self.company_id, organization_id__in=self.deny_departments
        )
        return allowed & ~denied

    def departments_filter(self):
        if not self.has_grant:
            return Q(pk__in=[])
        allowed = Q() if self.allow_all else Q(pk__in=self.allow_departments)
        return allowed & ~Q(pk__in=self.deny_departments)
