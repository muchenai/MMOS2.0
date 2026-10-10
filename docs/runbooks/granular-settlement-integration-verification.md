# Granular settlement integration verification

Date: 2026-10-08. Branch: `codex/granular-settlement-integration`.
Task 7 base: `f496a19302c0106ca181c8f8ac841e8e86e5b01f`.
This is local development evidence, not business deployment, mode switching,
external integration, main merge, remote push or production authorization.

## Runtime and migration boundary

The catalog has exactly 69 integrated actions; the converter coverage is
`legacy-69.v1`. The added 26 acceptance/finance/lifecycle actions enforce their
own read/action/project-view intersections, current scope/time/deny and original
state/version/money/evidence/idempotency rules. Lifecycle writes return only
project identity, status, version and action flags; an authorized summary GET is
separate. PM/PMO names do not grant finance. No auto-grant or auto-mode switch is
introduced. See the [canonical cutover procedure](granular-permission-cutover.md).

Three origins are checked: fresh empty owned E2E database; original annotation
`0035_granular_business_permissions` with IAM `0010_permission_conversion_state`;
original annotation `0035_staged_acceptance_settlement` with IAM
`0008_safe_pm_project_scope`. Both historical fixtures migrate the complete graph
and compare old ContentType/Permission IDs and links, role bindings, scopes,
denials and (when present) all six financial record types field-for-field.
New ContentTypes are allowed; old identities are not cleared. Their final mode
is LEGACY and catalog is exactly 69. Fresh runner checks occur after full migrate,
before seed/role initialization: LEGACY, all 69 permission definitions exactly
once, and zero roles/bindings/scopes. Applied checks/drift then run on each real
owned mode database. Empty/uncreated-base drift is definition evidence only.

## Real browser selection and sources

`pnpm test:e2e:project` has no mode/filter arguments and runs both modes serially:

| Mode | Actual testMatch files |
| --- | --- |
| LEGACY | `project-workflow.spec.ts`, `staged-settlement.spec.ts` |
| GRANULAR | `pmo-todos.spec.ts`, `permission-management.spec.ts`, `granular-permissions.spec.ts`, `staged-settlement.spec.ts`, `granular-settlement.spec.ts` |

All original cases remain, with the original shared staged business assertions
executed in both modes. Its CLOSE caller combines a successful minimal write with
a separate HTTP200 authorized summary GET; it does not restore a finance DTO on
write or grant the writer extra reads. The obsolete review selector is updated to
the actual independent-action button `内部审核通过`, without changing qualification.

Independent grant/revoke and return-only rights exist only in GRANULAR. Focused
selection uses `pnpm test:e2e:project -- --mode GRANULAR granular-settlement.spec.ts`.
Selecting that new file under default BOTH legitimately produces LEGACY no-tests
exit 1: that diagnostic is not successful coverage or a reason to enable skips.

All actors are synthetic. Only `permission_admin` is superuser. LEGACY ordinary
`financial_operator` has a historical RoleProfile/person binding with explicit
ALL scopes for exactly `view_project`, `view_settlement`, `manage_settlement`,
`record_receipt`; GRANULAR `legacy_financial_source` preserves that same actual
source through public protected preview/apply. No manage-all/change-project or
permanent person snapshot is used. Ordinary GRANULAR UI `financial_operator`
has no historical finance source, so UI withdrawal cannot be masked by conversion.
The shared source case performs real UI receipt recording in both modes and
checks PMO receipt POST403.

The new GRANULAR cases cover actual admin UI role grant/preview/save, ordinary
unallocated receipt POST200, UI revoke/save, recipient refresh/button removal and
actual-cookie/CSRF POST403. Other cases cover independent internal/customer return,
final-batch automatic OPERATING side effects, PM404/PMO200, history withdrawal,
lifecycle without summary, ledger without acceptance/receivable/summary reads,
minimal paged candidates and exclusion of fully invoiced/paid sources. They wait
for actual writes, loaded headings and resource responses before assertions.

Two bounded latency controls do not synthesize authorization or data:

- `/api/v1/annotation-projects/acceptances?...` is fetched from the actual Django
  service with the actual session; its unchanged HTTP200 response is held until
  real save200/capabilities200 have unmounted the confirmation. Fulfill completion
  precedes assertions that stale data cannot restore the action; POST403 remains.
  The held response is released in `finally` on failure.
- A named helper finds the actual mounted amount Field through private React
  fibers and invokes its original `@rc-component/form` `validateRules` unchanged.
  Both fulfilled/rejected results are held and then returned/rethrown unchanged.
  Real revoke/save and capability refresh unmount the form while it is pending;
  its released continuation makes zero POST, while an independent POST returns
  403. Original method restoration and release occur in `finally`. This is
  instrumented real-form latency evidence with private-framework coupling,
  not untouched black-box behavior; Task 6 permanent regressions are separate.

## Ownership, credentials and residuals

Runner requires local PostgreSQL 18, rejects deployed `E2E_BASE_URL`, pre-existing
exact names and incompatible major versions. Each run uses a new
`erp_e2e_<32hex>` database, distinct free loopback ports excluding 4175 and
`reuseExistingServer=false`. Proxy/Origin/CSRF/callback derive from those ports.
No business database, real login, Feishu/TOS network call or user process is used.
Sessions stay only in ignored `.tmp/erp_e2e_<UUID>/sessions.json`; trace/video and
credential/body logging are disabled. Windows Python 3.13 mode0700 uses current
user plus administrators ACL, not protection against privileged administrators.
Safety checks inspect real synthetic directory/file ACL SIDs read-only and keep
POSIX modes/exclusive creation checks. No global ACL is changed.

Cleanup targets exact owned IDs, verifies database absence, and removes the exact
session/owner files and empty directory. Pytest uses its unique hashed
`test_mmos_granular_*` name, without reuse/keepdb. An empty check base, if created,
is removed only after local/current-owner/zero-table/zero-session validation.

Historical frontend failures (312/1, 272/11 and source 229/2) remain failures with
unproven causes; later passing suites do not prove them harmless. Known CSS-parser,
Document-navigation, historic textarea NaN, Vite chunk-size, TOS SDK and CRLF
notices are not suppressed or attributed to speculative dependency causes.
Current warning counts and browser impact belong to the fresh gate record below.
Independent whole-branch review follows Task 7, before any Task 8 local merge.

## Fresh serial gates

The result table and exact frozen tree/log/cleanup record are filled only after
the current gates finish. Prior task counts are not current Task 7 evidence.
