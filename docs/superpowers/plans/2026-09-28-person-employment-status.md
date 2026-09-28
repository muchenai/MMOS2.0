# Personnel Employment Status Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a nullable, read-only employment lifecycle status to the ERP personnel master without changing existing enablement or Feishu flows.

**Architecture:** `hr.Person` owns the new value; Django Migration adds the nullable column and database constraint. HR output schemas expose it, while input schemas and all current writers remain unchanged. The React personnel list and edit dialog display the value only.

**Tech Stack:** Python 3.13, Django 5.2, Django Ninja, PostgreSQL 18, Pytest, React 19, TypeScript, Ant Design, Vitest, generated OpenAPI client.

**Spec:** `docs/superpowers/specs/2026-09-28-person-employment-status-design.md`

## Global Constraints

- Values: `EMPLOYED` (在职), `LEAVING` (离职中), `LEFT` (已离职); database `NULL` means unverified and UI shows `待确认`.
- Existing and newly created people remain `NULL`; do not derive this field from `Person.status`, Feishu directory status, or absence from a snapshot.
- The field is output-only this release. No input, manual editing, Feishu approval subscription, access-control change, or lifecycle side effect.
- Do not rewrite applied migrations. Generate a new `hr` migration; regenerate `contracts/openapi/schema.json` and `packages/api-client` when the response schema changes.
- Preserve unrelated worktree changes. Use `apply_patch` for edits and keep credentials out of logs.

## File Map

- `apps/erp-server/src/modules/hr/models/people.py`: enum, nullable field, database constraint.
- `apps/erp-server/src/modules/hr/migrations/00xx_*.py`: generated additive migration; inspect, do not hand-edit applied migrations.
- `apps/erp-server/src/modules/hr/schemas.py`: response-only field; `PersonInput` remains unchanged.
- `apps/erp-server/src/modules/hr/tests/test_foundation_models.py`, `apps/erp-server/tests/test_project_v1.py`, `apps/erp-server/src/modules/hr/tests/test_directory_import.py`: model, API, and import regression tests.
- `apps/web-admin/src/features/projects/MasterDataPage.tsx` and `.test.tsx`: list/edit display and UI tests; no form submission field.
- `contracts/openapi/schema.json`, `packages/api-client/src/generated/schema.d.ts`: generated contract artifacts.
- `docs/superpowers/specs/2026-09-28-person-employment-status-design.md`: mark confirmed after implementation.

---

### Task 1: Nullable Person field and database guard

**Files:**
- Modify: `apps/erp-server/src/modules/hr/models/people.py`
- Create: next generated `apps/erp-server/src/modules/hr/migrations/00xx_*.py`
- Test: `apps/erp-server/src/modules/hr/tests/test_foundation_models.py`

**Interfaces:**
- Consumes: existing `Person` Django model.
- Produces: `Person.employment_status: str | None`; allowed strings `EMPLOYED`, `LEAVING`, `LEFT`.

- [ ] **Step 1: Write the failing model test.** Add to `test_foundation_models.py`:

```python
from django.db import IntegrityError

@pytest.mark.django_db
def test_person_employment_status_starts_unverified_and_rejects_unknown_value():
    person = Person.objects.create(employee_no="EMP-STATUS-1", name="测试人员")
    assert person.employment_status is None
    person.employment_status = "UNKNOWN"
    with pytest.raises(IntegrityError):
        person.save(update_fields=["employment_status"])
```

- [ ] **Step 2: Run red test.** From `apps/erp-server`: `uv run pytest -q src/modules/hr/tests/test_foundation_models.py -k employment_status`; expect missing field or failed assertion.
- [ ] **Step 3: Add enum, field and constraint.** In `Person`:

```python
class EmploymentStatus(models.TextChoices):
    EMPLOYED = "EMPLOYED", "在职"
    LEAVING = "LEAVING", "离职中"
    LEFT = "LEFT", "已离职"

employment_status = models.CharField(
    max_length=16, choices=EmploymentStatus.choices, null=True, blank=True, default=None
)
```

Add to `Person.Meta`:

```python
constraints = [
    models.CheckConstraint(
        condition=(
            Q(employment_status__in=["EMPLOYED", "LEAVING", "LEFT"])
            | Q(employment_status__isnull=True)
        ),
        name="person_employment_status_allowed",
    ),
]
```

Run `uv run python manage.py makemigrations hr` and inspect the generated additive migration before running tests.
- [ ] **Step 4: Run green test and migration check.** `uv run pytest -q src/modules/hr/tests/test_foundation_models.py`; `uv run python manage.py makemigrations --check --dry-run`; expect pass and no changes.
- [ ] **Step 5: Commit.** Stage only model, migration, and model test; commit `feat(hr): add nullable employment status`.

### Task 2: Read-only HR API contract

**Files:**
- Modify: `apps/erp-server/src/modules/hr/schemas.py`
- Test: `apps/erp-server/tests/test_project_v1.py`
- Test: `apps/erp-server/src/modules/hr/tests/test_directory_import.py`
- Generate: `contracts/openapi/schema.json`, `packages/api-client/src/generated/schema.d.ts`

**Interfaces:**
- Consumes: `Person.employment_status` from Task 1.
- Produces: `PersonOut.employment_status: Literal["EMPLOYED", "LEAVING", "LEFT"] | None`; `PersonInput` stays without this key.

- [ ] **Step 1: Add failing API and import assertions.** Add this `test_project_v1.py` test using its existing `admin`, `post`, and `patch` helpers:

```python
def test_employment_status_is_read_only_in_person_api(admin):
    data = {"employee_no": "STATUS-1", "name": "测试人员", "status": "ACTIVE"}
    created = post(admin, "/api/v1/hr/people", data)
    assert created.status_code == 200
    assert created.json()["employment_status"] is None
    person_id = created.json()["person_id"]
    person = Person.objects.get(pk=person_id)
    person.employment_status = "LEAVING"
    person.save(update_fields=["employment_status"])
    assert admin.get("/api/v1/hr/people").json()["items"][0]["employment_status"] == "LEAVING"
    updated = patch(admin, f"/api/v1/hr/people/{person_id}", {**data, "name": "新姓名"})
    assert updated.json()["employment_status"] == "LEAVING"
    rejected = patch(admin, f"/api/v1/hr/people/{person_id}", {**data, "employment_status": "LEFT"})
    assert rejected.status_code == 422
    person.refresh_from_db()
    assert person.employment_status == "LEAVING"
```

In `test_directory_import.py::test_directory_import_upserts_by_employee_no_and_keeps_absent_people`, set `current.employment_status = "LEAVING"` and save before import, then assert `current.employment_status == "LEAVING"` after refresh.
- [ ] **Step 2: Run red tests.** From `apps/erp-server`: `uv run pytest -q tests/test_project_v1.py -k employment_status`; then `uv run pytest -q src/modules/hr/tests/test_directory_import.py`; expect the API test to fail on missing response field.
- [ ] **Step 3: Extend only output schema.** Add to `PersonOut`, not `PersonInput`:

```python
employment_status: Literal["EMPLOYED", "LEAVING", "LEFT"] | None = None
```

Do not change `save_person`, directory import, assignment, or lifecycle services. Regenerate with `pnpm api-client:generate` from repo root.
- [ ] **Step 4: Run green tests and contract check.** Run the focused Pytest command and `pnpm contracts:check`; expect all pass.
- [ ] **Step 5: Commit.** Stage schema, tests, OpenAPI snapshot, and generated client; commit `feat(hr): expose read-only employment status`.

### Task 3: Personnel master display

**Files:**
- Modify: `apps/web-admin/src/features/projects/MasterDataPage.tsx`
- Test: `apps/web-admin/src/features/projects/MasterDataPage.test.tsx`
- Modify: `docs/superpowers/specs/2026-09-28-person-employment-status-design.md`

**Interfaces:**
- Consumes: generated `Schema["PersonOut"]["employment_status"]` from Task 2.
- Produces: read-only list column and dialog value; no request-body property.

- [ ] **Step 1: Write failing UI tests.** Add a parametrized `MasterDataPage.test.tsx` test (the file already mocks `get` and imports `screen`, `render`, `fireEvent`, `AppProviders`):

```tsx
it.each([[null, "待确认"], ["LEAVING", "离职中"]] as const)(
  "shows read-only employment status %s",
  async (employment_status, label) => {
    get.mockResolvedValue({
      data: { count: 1, items: [{ person_id: 8, employee_no: "E8", name: "张三", status: "ACTIVE", position_name: "项目经理", employment_status }] },
      response: new Response(),
    });
    render(<AppProviders><MasterDataPage kind="people" /></AppProviders>);
    expect(await screen.findByText(label)).toBeInTheDocument();
    const headers = screen.getAllByRole("columnheader").map((node) => node.textContent);
    expect(headers.slice(-4)).toEqual(["职位", "在职状态", "状态", "操作"]);
    fireEvent.click(screen.getByRole("button", { name: "编辑人员" }));
    expect(screen.getByRole("textbox", { name: "在职状态" })).toHaveValue(label);
    expect(screen.getByRole("textbox", { name: "在职状态" })).toBeDisabled();
  },
);
```

Preserve existing save-body assertions: `employment_status` must not be added to requests.
- [ ] **Step 2: Run red UI test.** `pnpm --filter @enterprise-erp/web-admin exec vitest run src/features/projects/MasterDataPage.test.tsx`; expect missing column/value assertions.
- [ ] **Step 3: Implement display.** Add `employmentStatus?: Schema["PersonOut"]["employment_status"]` to `Row`, map `row.employment_status` to it, and use:

```tsx
const employmentStatusLabel = (value: Row["employmentStatus"]) =>
  value === "EMPLOYED" ? "在职" : value === "LEAVING" ? "离职中" : value === "LEFT" ? "已离职" : "待确认";
```

Insert the list column immediately after `职位` and before existing `状态`; insert a disabled `Input` labelled `在职状态` after the edit dialog's `当前职位`. Do not add to `personFields`, `MasterValues`, or `api.savePerson` body. Change the spec status from `待评审` to `已确认`.
- [ ] **Step 4: Run green UI test.** Repeat focused Vitest, then `pnpm lint` and `pnpm typecheck` from repo root; expect pass.
- [ ] **Step 5: Commit.** Stage only UI, test, and spec status; commit `feat(web): show read-only employment status`.

### Final verification

- [ ] From `apps/erp-server`, run `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q`, `uv run python manage.py check`, and `uv run python manage.py makemigrations --check --dry-run`.
- [ ] From repo root, run `pnpm verify:frontend`, `pnpm contracts:check`, and the existing relevant browser workflow `pnpm test:e2e:project`.
- [ ] Run `git diff --check` and `git status --short`; disclose any unrelated existing changes or environmental test limitations. Do not claim live Feishu approval integration.
