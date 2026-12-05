"""公开的单次对象范围；不能保存为后续写入或 Worker 的授权凭据。"""

from dataclasses import dataclass

from django.db.models import Q

from .authentication import ErpSessionAuth as ErpSessionAuth
from .authentication import cli_bearer as cli_bearer

# Shared finance disclosure contracts; re-exported objects keep OpenAPI identity.
from .finance_field_catalog import CONTRACT_FIELD_KEYS as CONTRACT_FIELD_KEYS
from .finance_field_catalog import FINANCE_FIELDS as FINANCE_FIELDS
from .finance_schemas import FinanceFieldAccess as FinanceFieldAccess
from .finance_schemas import FinanceFieldAccessMap as FinanceFieldAccessMap


@dataclass(frozen=True)
class DirectoryAccountCommand:
    company_id: int
    person_id: int
    assignment_version: int
    mapping_id: int
    mapping_version: int
    idempotency_key: str


@dataclass(frozen=True)
class OrganizationObjectScope:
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
            self.allow_all
            or (self.allow_departments - self.deny_departments)
            or (self.allow_people - self.deny_people)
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

    def department_allowed(self, department_id):
        """已确认存在的部门 ID 与 SQL 范围使用相同 allow/deny 规则。"""
        return (
            self.has_grant
            and department_id not in self.deny_departments
            and (self.allow_all or department_id in self.allow_departments)
        )

    def assignment_department_allowed(self, person, department_id):
        """人员授权只允许原部门内调整，不隐式授予跨部门目标权限。"""
        return (
            self.has_grant
            and department_id not in self.deny_departments
            and (
                self.allow_all
                or department_id in self.allow_departments
                or person.pk in self.allow_people
                and department_id == person.organization_id
            )
        )
