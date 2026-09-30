# Explicit business permission cutover

The permission migrations only register definitions and conversion state. They do
not grant granular actions or change the LEGACY mode. The conversion command is a
separate deployment action; do not execute it against a business database as part
of development or test setup.

Before deployment, complete the owning services and frontend in the same release.
Every entry of `iam.permission_catalog.BUSINESS_CATALOG` must have
`integration_status="integrated"` because the caller actually enforces it. Do not
change this metadata merely to bypass a blocked conversion. A pending entry makes
application fail even if the source mapping itself is equivalent.

Take a protected database backup and record the matching code version. Install the
complete migration graph before serving requests. Use an active superuser ID and
store preview reports outside **every** Git checkout:

```powershell
python manage.py permission_cutover --actor-id ID --preview --output ABSOLUTE_EXTERNAL_PATH
```

Review `candidate_sources`, `source_snapshot`, `comparisons`, `differences`,
`blocked_reasons`, `pending_configurations`, `pending_integrations`, `fingerprint`
and `revision`. The report contains a signed preview credential. Protect it as a
deployment artifact; do not commit it, paste it into audit reasons, or publish it.
The command refuses an existing output file rather than replacing a reviewed
report. A preview rolls back its candidate writes; it does not switch the mode.

Only after reviewing an unblocked, current preview, apply it as an explicit release
step in a stopped/controlled deployment window:

```powershell
python manage.py permission_cutover --actor-id ID --apply --preview-token TOKEN --reason REASON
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
scope, so distinct windows are not collapsed.

Non-expiring Django direct/group rights become explicit linked-person grants with
source IDs. The batch stores a whitelist snapshot of groups, group permission
edges, memberships, direct permission edges, roles and role permission edges.
That immutable batch snapshot is the historical source of truth. Live Django
groups remain available for unmigrated customer, identity and audit management;
changing a live mixed group's membership neither grants nor revokes granular
operations. Manage granular grants through the IAM editor after conversion.

Pending HR/organization RoleProfile configurations and previously unused granular
configurations stay pending and cannot become effective automatically. Dormant
automatic CRUD permissions are not candidates. Unlinked or not login-ready
legacy grant holders block conversion. Unsupported ranges, manage-all denials,
self-only project-view denials, and project-view denials combined with a
manage-all source are conservatively blocked. The last combination is checked
across the source graph, so it can require manual resolution even for currently
disjoint people. No temporal or departmental source becomes a permanent person
snapshot to evade these blocks.

Comparisons cover synthetic own/other records and the required view intersections;
they do not rely on the number of current projects. Business callers must retain
owner-only application writes, policy-role reviewer qualification, full-view
review requirements, and the direct-create department condition. Conversion is
not authorization to skip those domain checks.

Do not roll back by re-enabling old code against a database with newly revoked
granular grants. Stop service and restore a verified matching code/database backup
only after assessing business writes made since cutover. This command provides no
automatic reverse cutover.
