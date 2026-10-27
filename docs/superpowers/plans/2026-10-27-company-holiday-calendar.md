# Company Holiday Calendar Implementation Plan

> **For agentic workers:** Use subagent-driven-development for the implementation and independent review. Keep runtime deployment separate.

**Goal:** Generate and refresh the company work calendar using the approved holiday-cn feed, preserving manual overrides and requiring confirmation for historical effects.

**Architecture:** Integration owns bounded HTTP reads and strict validation; organization owns immutable dataset snapshots, company opt-in policy, preview/apply and calendar days. Existing operating services retain ownership of recalculation. React uses generated client APIs and the existing company calendar screen.

**Tech Stack:** Django 5.2/Python 3.13, PostgreSQL 18, Celery/Redis, React/Ant Design, generated Ninja contracts. No new dependencies.

**Spec:** User approved Monday-Friday work, weekend rest, national holidays and makeup workdays; holiday-cn auxiliary feed with government paper links; manual priority, historic change confirmation, unavailable year no inference. This plan records the approved specification.

## Global Constraints

- Do not migrate the business DB, deploy, enable live schedules or edit private launchers. Work in this isolated worktree from main ab4f841; preserve unrelated uncommitted main edits.
- Do not change IAM capability scope: calendar management continues to require annotation.manage_operating_sources all scope and an active authenticated actor. All read/write endpoints authorize before networking or disclosing data.
- Use https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/{year}.json only. No user URLs, redirects, cookies, credentials or corporate data in requests. Existing httpx dependency only; bounded timeout and <=1 MiB response. Accept supported years 2004..2100, only strict integers.
- Feed is third-party, not official. Retain paper links, SHA256/version, checked/fetched time and source URL. A gov.cn link is provenance, not proof of semantic authenticity. Never execute downloaded data.
- Reject malformed/empty/unpublished/incomplete annual feed; require all seven standard holiday names (元旦、春节、清明节、劳动节、端午节、中秋节、国庆节), unique valid same-year dates, strict booleans and bounded day count. Validate https government paper links without fetching arbitrary paper URLs. No automatic fallback to weekday-only year.
- Existing CompanyCalendarDay rows are MANUAL by default. Automatic generation NEVER overwrites these, including values equal to national baseline. Manual editing an automatic day converts it to MANUAL and audits it.
- For valid approved year, generate every date (365/366) using weekday baseline then explicit holiday/makeup overrides. Local timezone is Asia/Shanghai; do not use host timezone implicitly.
- Initial generation, future changes and past changes have explicit preview. Today and earlier are protected history: require an explicit confirmation flag to change or fill them. Automated refresh can only apply tomorrow onward, leaving protected changes pending for review.
- Preview/apply uses immutable source snapshot and a short-lived signed token or stored preview binding actor/company/year/source/content versions. Recheck permissions and company validity under the company lock; refuse stale/tampered/cross-user/cross-company preview. Repeated apply is idempotent; never duplicate audit or recompute.
- Automatic refresh requires per-company explicit opt-in, with granting user recorded and permission revalidated at execution; revoked/inactive actor fails closed. Bounded retries and observable error/status, no externally sent notifications. Refresh current and following year, including unavailable-year reporting; no default production opt-in. Celery Beat entry can exist in base settings, but deployment whitelist remains untouched.
- Keep previous effective data on HTTP/validation failures. Concurrent/manual edits must not be lost. Source refresh alone must not silently change historical data or manual overrides.
- Calendar changes affect month denominators: invalidate affected monthly operating calculations via annotation public services, not direct cross-module writes. Batch invalidation, no per-day network/task storm. Metadata-only no-op does not force financial recalculation. Existing manual editing must retain audit/version semantics.
- Conservative historical-impact boundary: auto-apply only from the first day of NEXT Shanghai month, because a future date in the current month can change earlier weeks' denominator. Current/past month work-status changes or fills require explicit historic-impact confirmation in preview/apply. Report pending current-month changes rather than silently altering totals.
- UI displays daily category, holiday name, automatic/manual source, source link/version and sync status. Provide annual preview, explicit historic acknowledgement, apply, opt-in switch and refresh. Preserve month filtering and bulk manual edits. Errors preserve current data; 401/403 clears it.
- Do not commit unless requested; provide reviewable diff and reports. No new secrets, live account changes, live tests or business writes.

### Task 1: Deliver the annual calendar workflow end to end

**Files:**
- Create integration use case `apps/erp-server/src/modules/integration/use_cases/holiday_calendar.py`, expose through integration/services.py and add focused adapter tests.
- Extend organization/models.py with calendar provenance, immutable annual dataset and company synchronization policy/status as needed, using a new migration after 0008. Keep existing models and migrations intact.
- Create organization/use_cases/holiday_calendar.py; extend calendar.py manual writes, services.py facade, calendar_schemas.py/calendar_api.py, tasks.py. Add bounded default-off automation setting/schedule in erp_server/settings/base.py using existing conventions.
- Add tests/test_company_holiday_calendar.py for service/API behavior and migration defaults; keep tests/test_operating_sources_db.py passing.
- Extend CompanyCalendarEditor.tsx; split annual preview control into CompanyCalendarAutomation.tsx if needed; extend sourceApi.ts using generated schemas and add component tests.
- Generate contracts/openapi/schema.json and packages/api-client/src/generated/schema.d.ts via pnpm api-client:generate.
- Add docs/runbooks/company-holiday-calendar.md describing feed limitations, opt-in, failure behavior, provenance, review/recompute and deployment (not performed).

**Interfaces:**
- `integration.services.fetch_holiday_calendar(year: int) -> dict` returns validated `{year, papers, days, source_url, digest}`; each day `{date: ISO string, name: str, is_working_day: bool}`. May raise a safe domain error for unavailable, invalid or download failure; callers do not expose raw response.
- Organization facade provides preview/apply/sync policy functions. Define API DTOs before frontend usage; do not bypass generated client with handwritten requests.
- Existing `save_calendar_day` remains supported and marks MANUAL. Existing `company_calendar_projection` continues to return missing days instead of inferencing them at read time.

- [ ] Write adapter RED tests for real parser decisions: 2026 Jan4/Oct10 makeup work, Oct1 holiday, duplicates, boolean strings, year mismatch, no papers, partial annual names, timeout/oversize/redirect/no publication. Then implement and GREEN. Read actual upstream schema, not assumptions.
- [ ] Write backend RED tests: annual 365/366 generation, weekend/weekday overrides, unknown years fail without writes, existing manual rows preserved, opt-in off by default, permission before network, tampered/stale/wrong-user preview rejected, past protected, confirmed past writes audited, replay no-op, concurrent manual version conflict, unchanged refresh no extra versions, changed-source preview pinning, no grant after permission revoked, future automatic refresh and pending history, source failures preserve previous days.
- [ ] Implement models and migration, service boundary and locked preview/apply, audit and month-aware recalculation. Run isolated PostgreSQL tests with explicit Redis cache/Broker/result URLs. No live database connection.
- [ ] Write frontend RED tests: explicit annual generation, confirms past acknowledgement before apply, preserves manual bulk edits, shows third-party source, unavailable-year/error state, disabled pending actions, permission loss. Implement UI and generated client integration; GREEN.
- [ ] Add a mocked Playwright scenario for annual preview/apply and mobile layout if practical, without real DB/network writes.
- [ ] Verify Ruff/ESLint via pnpm verify:static, pnpm typecheck, focused backend/frontend and existing operating calendar regression, Django check and makemigrations --check using isolated services, generated contracts. Include exact command/counts and limitations in report.
- [ ] Self-review all touched code and provide report at scratch/company-holiday-calendar-report.md. No commits, merges, production migration or deployment. Root will dispatch independent review.

## Review checkpoints

| Pair / task | Interface check | Result |
|---|---|---|
| Integration -> organization | validated snapshot DTO, immutable digest | Defined above; no arbitrary URL |
| Organization -> UI | generated DTOs, preview token and permission | Generated after backend; UI cannot infer authorization |
| Calendar -> operating | affected calendar month recalculation | Public service boundary, explicit history acknowledgment |
| Task 1 | tests cover unavailable year/manual priority/history/races/permissions | Consistent; no deployment authorized |

## Execution record

- Baseline: main ab4f841, separate worktree avoids live 4185 model hot-reload failures.
- Main's unrelated description-removal edits remain untouched.
