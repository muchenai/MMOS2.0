# Granular business permission cutover

> **2026-12-22 更新（LEGACY 退役 1C，迁移 `iam.0048_fresh_install_granular`）**：空库新装跑完整迁移图后直接处于 GRANULAR，不再需要执行下面的切换命令。迁移只改"没有任何用户、Django 组权限、角色绑定和授权范围"的库；已有数据的库保持原样。生产和 LAN 早已是 GRANULAR。本手册只适用于仍处于 LEGACY 且有授权数据的旧库，LEGACY 退役完成后整体归档。全新环境的 PMO 审核人策略用 `configure_pmo_policy` 配置，见 [权限说明](../permissions/README.md)。

2026-10-09 integrated runtime: all 86 business actions are integrated in code and covered
by explicit legacy mapping and domain comparison (`retained-execution-files.v3`).
The catalog retains eight read-only historical definitions (94 total). This does not
mean a business environment has been converted. Read `permissions_mode` from the
capabilities API or permission page. Development acceptance applies only to owned,
random local test databases. No business cutover was performed by this task.
The complete action catalog and per-action constraints are in the approved
[business permission specification](../superpowers/specs/2026-09-30-granular-business-permissions-design.md#权限目录).
The 26 acceptance, settlement and lifecycle actions follow the
[settlement integration specification](../superpowers/specs/2026-10-08-granular-settlement-integration-design.md).

The permission migrations only register definitions and conversion state. They do
not grant granular actions or change the LEGACY mode. The conversion command is a
separate deployment action; do not execute it against a business database as part
of development or test setup.

## Complete migration graph: three supported origins

Use the full graph from a fresh empty database, the original
`annotation.0035_granular_business_permissions` branch, or the original
`annotation.0035_staged_acceptance_settlement` branch. Do not rewrite either
applied 0035 migration or stop at an intermediate state. Upgrade preserves old
ContentType and Permission primary keys, role bindings/scopes/denials and financial
rows; new definitions may add ContentTypes but never clear old identities.
After migration, the runtime catalog contains exactly 86 integrated actions and
the mode remains LEGACY. Fresh migration creates no automatic role, binding or
scope grants. Conversion requires the separate protected preview/apply below.
Definition drift checked against an uncreated or empty base is not applied-history
proof; isolated browser checks run after complete migration in both mode databases.

Deploy the owning services, generated contract/client and frontend in one matching release.
Every entry of `iam.permission_catalog.BUSINESS_CATALOG` must have
`integration_status="integrated"` because the caller actually enforces it. Do not
change this metadata merely to bypass a blocked conversion. A pending entry makes
application fail even if the source mapping itself is equivalent.

Take a protected database backup and record the matching code version. Install the
complete migration graph before serving requests. Use an active superuser ID and
store preview reports outside **every** Git checkout:

Before invoking the command, independently verify that the existing parent directory
is private and operator-controlled (POSIX mode 0700 or an equivalent protected Windows
DACL allowing only the operator and trusted administrative/system principals). Refuse
a shared, inherited world/group-readable, symlink/reparse-point or unverified parent.
The CLI validates the checkout boundary and exclusively creates the output file; it
does **not** enforce parent privacy or set restrictive ACLs. Exclusive creation is not
confidentiality. Use a fresh filename, verify the file ACL before review, and retain,
redact or remove reports under the protected deployment-artifact policy.

```powershell
uv run python manage.py permission_cutover --actor-id ID --preview --output ABSOLUTE_EXTERNAL_PATH
```

Review `candidate_sources`, `source_snapshot`, `comparisons`, `differences`,
`blocked_reasons`, `pending_configurations`, `pending_integrations`, `fingerprint`
and `revision`, plus `converter_coverage` (version and exact implemented/missing
operations). Runtime integration alone does not certify conversion readiness;
missing mapping/comparison coverage blocks protected apply. The report contains a signed preview credential. Protect it as a
deployment artifact; do not commit it, paste it into audit reasons, or publish it.
The command refuses an existing output file rather than replacing a reviewed
report. A preview rolls back its candidate writes; it does not switch the mode.

Only after reviewing an unblocked, current preview, apply it as an explicit release
step in a stopped/controlled deployment window:

```powershell
uv run python manage.py permission_cutover --actor-id ID --apply --preview-token TOKEN --reason REASON
```

Unapplied tokens expire after five minutes. Changed configuration, permissions,
memberships, identities, assignments, policy, catalogue or effective time boundary
requires a fresh preview. The conversion takes the organization structure lock
then PostgreSQL table locks over its inputs, including legacy M2M relations; lock
acquisition times out after five seconds. No service should run a mixed old/new
release. The conversion and audit commit atomically. A successful identical token
can be retried after its preview expiry; it returns the recorded batch/revision
without recreating grants that were subsequently revoked.

## Source semantics and blocked cases

Role bindings keep their role, person/department/position target, descendant flag,
active status and binding window. Scope copies keep their own active status and
window. Original IAM bindings/scopes remain read-only historical rows and are
excluded from granular decisions. Each copied binding corresponds to one source
scope, so distinct windows are not collapsed. The one addition is acceptance
review: every current (non-historical) binding of the PMO review-policy role gets
one extra copied binding that carries only acceptance approve/return at `all`,
keeping that binding's target, active status and window.

Non-expiring Django direct/group rights become explicit linked-person grants with
source IDs. The batch stores a whitelist snapshot of groups, group permission
edges, memberships, direct permission edges, roles and role permission edges.
That immutable batch snapshot is the historical source of truth. Live Django
groups remain historical input, not a GRANULAR fallback for customer, identity-link,
permission-read or audit management; changing a live mixed group's membership neither grants nor revokes granular
operations. Manage granular grants through the IAM editor after conversion.

Pending HR/organization RoleProfile configurations and previously unused granular
configurations stay pending and cannot become effective automatically. A stopped
configuration (`is_active=false`) is different from pending integration: stopped
sources retain their state; pending old definitions never gain new runtime effects
merely because the catalog status changes. Dormant
automatic CRUD permissions are not candidates. Unlinked or not login-ready
legacy grant holders block conversion. Unsupported ranges, manage-all denials,
self-only project-view denials, and project-view denials combined with a
manage-all source are conservatively blocked. The last combination is checked
across the source graph, so it can require manual resolution even for currently
disjoint people. No temporal or departmental source becomes a permanent person
snapshot to evade these blocks.

Project view maps acceptance read/history; project edit maps acceptance
create/edit/submit/void and START/FINAL_REVIEW/REOPEN. The actual manage/edit/view
combination maps customer decisions and ESTABLISH/SETTLE/CLOSE. Since `44107a86`
LEGACY acceptance review/return also requires the current PMO review-policy
qualification (policy-role binding plus manage and full project view), so
management sources no longer copy it. Only the policy-role bindings receive it (see
above), and GRANULAR intersects it with project view and acceptance view. Old
managers without the policy role have no acceptance review before or after the
switch. A policy-role holder whose management combination, window or denials do
not cover the same range produces an effective runtime difference and blocks the
cutover; resolve it under a separately reviewed authorization decision. PMO names do
not grant finance: old `view_settlement` maps only four financial reads,
`manage_settlement` only invoice create/reverse, and `record_receipt` only receipt
create/allocate/reverse and allocation reverse. Read and action sources preserve
their independent windows/scopes; owning services intersect them with project
view and the corresponding ledger read. Original DRAFT batch invoicing, minimal
options, state, money and evidence rules remain in effect.

All three old finance codes are archived sources and deprecated configuration
inputs. Mixed roles must preserve their exact old-code set; archived sources and
pending configurations cannot become new grants. Retained customer/IAM/audit rights
use explicit GRANULAR sources. Audit permissions union both view-code allows before
subtracting all denies; self means the audit actor is the caller, not a project PM.

Execution actions, output configuration, quotation and controlled-file purposes are
independently enforced. Upload/download compares the exact purpose and owning
object/action intersection; a project-only or finance-only historical source can
have a real file-purpose difference and must remain blocked. Do not add quotation
or file grants to real accounts solely to make conversion pass. Resolve each source
under a separately reviewed authorization decision, then obtain a new preview.

Nonhistorical ACTIVE requirements block conversion: the historical arbitrary-PM
`POST /projects` flow is incompatible with the supported own-application flow.
GRANULAR returns 409 for that old creation endpoint. Inventory integrations before
cutover; separately authorize data remediation or integration migration. Never
change requirement state simply to make a preview pass.

Comparisons cover synthetic own/other records and the required view intersections;
they sample both sides of scope/binding time boundaries and employment dates,
including future grants, and do not rely on current project counts. Public V1
projects require a PM and requirement; lawful nullable LEGACY projects are
excluded from public project queries in both modes. Pure adapter `owner=None`
capabilities must not be mistaken for access to a persisted public object.
Unexplained or nonrepresentable scope/source intersections block conversion.
Business callers must retain
owner-only application writes, policy-role/superuser reviewer qualification,
application-view/action intersections (no extra full-project-view requirement),
no self-review, and the direct-create department condition. Conversion is
not authorization to skip those domain checks.

Do not roll back by re-enabling old code against a database with newly revoked
granular grants. Stop service and restore a verified matching code/database backup
only after assessing business writes made since cutover. This command provides no
automatic reverse cutover.

## Release rulings and operator limits

1. Immutable conversion source snapshots are the historical authority for mixed
   Django sources; live Group membership cannot change GRANULAR authorization.
2. Qualified application-only reviewers need the application view/action
   intersection, with no self-review. Project view does not grant application review.
3. GRANULAR rejects historical arbitrary-PM creation. Incompatible existing states
   block conversion rather than being silently rewritten.
4. Recommendation, secondment and recruitment have independent API actions only;
   this release adds no resource workbench or external provider integration.
5. Existing mixed roles may preserve exactly their deprecated-code set while
   editing current actions. New roles cannot select deprecated codes; historical
   bindings/scopes remain read-only. Old codes never bypass granular denials.

The isolated default browser command executes two separate owned databases:
LEGACY retains `project-workflow`, real V2 quotation and shared staged settlement; GRANULAR retains
`pmo-todos`, `permission-management`, `granular-permissions`, the same staged
settlement assertions, real V2 quotation/acceptance, retained IAM/audit grant/revoke
and new independent settlement cases. Ordinary historical
finance source behavior runs in both modes; independent return-only/customer-return
and UI grant/revoke cases run only in GRANULAR because LEGACY has no such rights.
This proves supported modes, not compatibility of removed creation with GRANULAR.

Use [runtime completion verification](permission-runtime-completion-verification.md)
for current evidence; earlier verification is historical provenance only.
Review backup access controls, stopped writers/workers, release SHA, the full graph,
preview blockers and the post-cutover browser/API checks before resuming service.
Preview is an authorization comparison, not proof that every external integration
has migrated. Unknown identities, nonrepresentable temporal combinations and
unexplained differences require resolution, never a force flag or mode-table edit.
Do not print Session, OAuth/CSRF tokens, preview credentials, salaries, identity
documents or complete personnel/requirement bodies in logs. Keep the preview file
outside checkouts under operator-only filesystem access; the CLI does not set ACLs.
The apply CLI accepts a token argument: avoid shell transcripts/history and process
argument collection, or call the public service from a protected Python operator
session reading the reviewed file without printing its token. No credentials belong
in screenshots or release evidence.
