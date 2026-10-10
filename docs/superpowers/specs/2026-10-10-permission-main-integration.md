# Permission runtime / local main integration

User authorized pushing and merging the permission branch into main, then selected
option 2: include the five committed local-main changes; leave six uncommitted
files unchanged. No deployment, business migration or authorization cutover.

## Fixed inputs

- Permission source: `bd26f93a19dddff5956ec52611dce843d34134c4`.
- Local main: `39039272dcd55e2028b86885e47263e1b979151e`.
- Remote main observed: `54dc1e6d60c4bd8b919dcb20599dba43863f7293`.
- Five main commits: `1e7ab3f`, `ae031fe`, `ccf4e8f`, `b2627ee`, `3903927`.
- Work only in `.worktrees/permission-runtime-readiness` on its existing branch.

## Required result

Retain the five commits' workflow summaries, status/security tags, optional
pause/resume reason behavior, expanded project basics/personnel editing and
reorganized project details/current personnel, together with unified granular
permissions, scopes, explicit denies, expiry, protected projections and mounted
permission invalidation. All new main readers/writers must consume existing exact
permission semantics; no legacy fallback, new grants or domain-rule bypass.
If a genuinely new action has no approved equivalent, report before inventing one.

Keep all historical migration files byte-identical; add a merge node for actual
leaves, regenerate OpenAPI/client and prove complete graph with preserved identities
and business data in owned PostgreSQL 18 databases. No real database access needed.

Run the merged backend and frontend full tests once, static/build/contract checks,
and relevant real browser workflows. Diagnose concrete failures with bounded
focused checks; never inflate timeouts, suppress failures or blindly repeat full
suites. Record original failures and exact follow-up results. Review before push.

Push only fast-forward updates after rechecking remote main; never force push.
Do not alter the primary checkout's HEAD/index/files while its uncommitted work is
present. Remote main can receive the tested merge from the isolated branch while
the local main checkout remains untouched; report that distinction explicitly.

## Protected primary changes

Six files: ProjectDetail.layout.test.tsx; detail/ProjectDetailFields.tsx;
detail/ProjectDetailOverview.tsx; detail/ProjectPersonnel.tsx;
detail/project-detail.css; tests/e2e/project-specs/project-detail-layout.spec.ts.
The first five live under apps/web-admin/src/features/projects/.
Observed unstaged diff hash `6a8b56351b8406723755ef4a7b6b23480ba2542d`,
empty staged diff hash `e69de29bb2d1d6434b8b29ae775ad8c2e48c5391`.

