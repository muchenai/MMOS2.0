# Local worktree integration — 2026-10-26

## Scope and preservation

User requested committing remaining local changes, integrating them and pushing main. No deployment, business database migration, stash application or workspace deletion is included.

Baseline: `cadc9ac4dcd57dc93160034366055bc8807ddce5`.
Eight dirty worktrees contained 197 file entries (not unique paths). All entries were captured in separate preservation commits using temporary indexes, without changing source files or their original indexes. Before capture, HEAD and every file's filtered Git blob hash were checked against the inventory.

| Workspace | Files | Preservation commit | Integration |
| --- | ---: | --- | --- |
| Primary workspace | 45 | `4da0c2d` | Existing/superseded code; retain main, supplement historical customer deployment notes |
| hr-approval-history-perf | 4 | `646dbd7` | All exact blobs already in main history |
| lan-main-759452a | 3 | `f4c65cd` | Header normalization already integrated; retain newer unformatted/formula-aware reader |
| project-flow-rev7 | 8 | `f9f2306` | Integrate new changes and parent commits `97bcc9f`, `23b3d55` |
| granular-main-merge | 21 | `3bc51e6` | All exact blobs already in main history |
| organization-sync-integration | 6 | `5c87238` | Five exact historical blobs; sixth is outdated uncommitted-status wording |
| output-source-onboarding | 51 | `102a2cb` | All exact blobs already in main history |
| quotation-signing-review | 59 | `09bd6e5` | 54 exact historical blobs; remaining audit/contract/docs snapshots precede newer features |

176 entries match a blob already reachable in main history. Of the other 21 entries, eight contain new revision-seven work. The remaining entries are combined or superseded older snapshots, except the supplementary historical customer deployment note. Generated contracts are regenerated from current schemas, never replaced by old snapshots. Project responsive tests and layout retain the newer complete implementation, not the older draft. Audit changes already exist in the current expanded whitelist; copying the old file would remove newer audit events.

Preservation-only merges deliberately retain the current tree. Their purpose is recoverability and traceable reconciliation, not reintroducing old code. The complete original snapshots remain available through their commit IDs. Eleven historical stash entries are not applied or deleted.

## Actual functional delta

- Final acceptance approval closes the business project while financial completion remains independently tracked; retry paths retain idempotence.
- Submitted acceptance quantity must be a strictly positive numeric value, retaining decimal precision; zero monetary amounts remain allowed.
- Customer name uniqueness uses case-insensitive, edge-whitespace-normalized comparison, with service errors plus a database constraint.
- Sheets styled text and embedded images are normalized without coercing numeric/date values through formatted text.

## Deployment boundary

Migration `0081_customer_name_unique` is not run on the business database by this integration. Historical normalized duplicate customer names must be resolved before a later deployment; the migration must not silently rename or merge customers. No running LAN service, Feishu switch or account permission is changed.

## Verification

Candidate verification uses isolated PostgreSQL 18 and Redis containers. Static checks, typecheck, contract regeneration, production build and 30 focused mocked-browser scenarios passed before final backend completion. A read-only review found no blocking issue; full test results are recorded after verification finishes. These checks are not a claim that remote GitHub Actions passed; Actions was previously blocked by organization billing.
