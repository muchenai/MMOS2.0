# Quotation amendments — merged-main integration acceptance

Date: 2026-10-16 (Asia/Shanghai). **Fresh merged-tree verification: PASS, with the explicitly deferred nonblocking M1 below.** Final whole-branch/publication approval belongs to the controller.

## Result and publication boundary

Final frozen backend: **3384 passed, 3 explicitly guarded browser skips, 8 warnings**, native exit0, 2259.65s. JUnit confirms all3387 collected nodes, zero failures/errors. Frontend **825 tests**, browser **24 scenarios**, and runner safety/protocol **22 tests** passed on byte-identical relevant sources. Post-run source stability, four upgrade/permission regressions, all61 screenshot hashes and owned-database cleanup were independently checked by the derived final proof described below. This is isolated verification, not production deployment or real external integration acceptance.

All work uses the integration worktree `D:/project/Intelligent Business Analysis Platform/.worktrees/quotation-amendments`, branch `codex/quotation-amendments-main-integration`. No subagents or push by this worker. The controller owns final whole-branch approval and any user-authorized remote-main push. Remote publication is **not** a local deployment: no main-checkout update, live service restart, business-database migration, real Feishu request or real TOS write was performed. This report does not authorize those actions.

## Source and history

- Pinned main: `5401065555e0d2749a699e9b916bf1ea3ba12f61`.
- Pinned feature: `5367160ce4de2093f96ebd37fa8f78a0f6dfb184`.
- Real merge: `9e48958b1b56a261015dee34c99858d2fdd68424`, with those exact two parents; both ancestors retained. No squash/cherry-pick. Historical migration diffs against both parents contain additions only, not edits/deletions.
- Reviewed integrated runtime/frontend source: `212cbf8841788e2d618a4428bb66a8791c6774a5` (includes child-project finance-entry fix after Task1 review).
- Final runtime/test freeze: `21c1535bbe8d125c7728f82beb034dedd85168a5`; tracked tree clean before full run.
- Source manifest:1327 tracked files, excluding only this intended final report. `task-2-r5-freeze-manifest.json` SHA256 `9df8485b767302346d7eef2d65681a5543c2bc065d1dbc194f39adbe704b956b`.
- `task-2-r5-proof-scope.json` SHA256 `efa6839e6e5c0f7e04b18ff7fb7bebbf7396130ce46dbfb7673f2f459b12a589`: exactly five backend test files differ from reviewed212cbf8; **1322 other files byte-identical**, including every runtime/frontend/contract/browser spec/runner/migration. Previously green frontend/browser/safety evidence therefore remains applicable, without redundant reruns merely for test fixture names.
- `task-2-r5-post-manifest.json` is byte-identical to the pre-run freeze: same1327 files/head and SHA256 `9df8485b767302346d7eef2d65681a5543c2bc065d1dbc194f39adbe704b956b`. No tracked-source changes during the full run. A later report-only commit is not a new runtime source freeze.

## Isolated execution and database safety

Environment-dependent commands dot-source `D:/project/Intelligent Business Analysis Platform/scratch/local-env.ps1 -TestEnvironment`. Only PostgreSQL18.6 (`server_version_num=180006`) at127.0.0.1:55445 and Redis127.0.0.1:55446 are in scope; never PG5432/Redis6380. No live runtime environment file is used.

Owned fresh base `mmos_integration_t2_20261016_1200_b84f`; full test database `test_mmos_granular_a15081c37e18932193f5`. Diagnostic key `mmos_integration_t2_diag_20261016_b84f` derives `test_mmos_granular_2e75447bea60269e2350`; no diagnostic base was created. Exact owner/host/port/PG-major guards precede create/drop; existing databases are refused. Task1/other databases remain untouched.

Driver sets TOS disabled, Feishu app credentials blank, project group integration disabled, memory Celery broker/result backend. Browser runner installs its own synthetic credentials, strict httpx MockTransport, InMemoryStorage and offline eager tasks. Runner safety checks exercise protected Windows DACL ownership and exclusive credential-file creation before writes; no authentication backdoor or real user session.

Browser DBs `erp_e2e_87b906cacb8d4492a6dd22b11ceb686b` (LEGACY) and `erp_e2e_ab2931ab573c4f6991b119f516fcce6a` (GRANULAR) were removed by normal runner cleanup and verified absent; private credential/owner/protocol directories removed. After the successful full process exited, precleanup inventory found only the owned base present; the full/diagnostic/browser test DBs were already absent. Dropped only the owned base after owner/port/PG18 checks; final inventory confirms all six exact owned names absent (`task-2-precleanup-db-status.json`, `task-2-final-db-cleanup.log`, `task-2-final-db-status.json`). Synthetic data can be regenerated from migrations/seeds; no business/Task1 database touched. The full driver/uv/pytest/two-Python chain exited and exact PID inspection found no residue.

## Verification commands and actual outcomes

Backend commands run from `apps/erp-server`; workspace/browser commands from the integration root. `<owned>` means the ignored evidence namespace listed below, not a shared test database or old plan directory. All passing rows have native exit0; failures are separately retained below.

| Check / command | Actual result | Duration |
| --- | --- | --- |
| `uv run ruff check .` | All checks passed | latest0.079s |
| `uv run ruff format --check .` |754 files already formatted | latest0.091s |
| `uv run python manage.py migrate --noinput` |Fresh empty owned base, entire merged graph; no `--fake` |30.420s |
| `uv run python manage.py check` |No issues,0 silenced | R5 2.879s |
| `uv run python manage.py makemigrations --check --dry-run` |No changes detected | R5 2.983s |
| `uv run pytest --maxfail=0 --junitxml=<owned>/task-2-backend-r5.xml` |**3384 passed,3 skipped,8 warnings; JUnit3387,0 failure/error** | Pytest2259.65s;command2263.921s |
| `pnpm lint` |Workspace lint, no errors/warnings |12.979s |
| `pnpm typecheck` |Workspace selected packages pass |3.597s |
| `pnpm --filter @mmos/web-admin exec tsc -b --force` |Forced web compilation passes |10.065s |
| `pnpm test:web` |**80 files /825 tests passed** | Vitest284.68s,command286.006s |
| `pnpm build:web` |3319 modules built; bundle advisory below | Vite6.45s,command7.712s |
| `pnpm contracts:check` |OpenAPI snapshot/generated client up to date |5.281s |

The final full uses explicit `--maxfail=0`, no `-x`; default addopts is only `-q --strict-markers`. No selection, weakened assertion, new skip or warning suppression. Started2026-10-16 13:38:03.2214959+08:00, ended14:15:47.1420622+08:00, native exit0. Full JUnit independently parsed as3387 tests /0 failures /0 errors /3 skips; exact skip reasons below. Coverage percentage was not measured and is not claimed.

Runner safety/protocol command:

`uv run --project apps/erp-server pytest tests/e2e/test_runner_safety.py tests/e2e/test_output_protocol.py tests/e2e/test_group_protocol.py tests/e2e/test_attendance_protocol.py -o addopts='--strict-markers' -q --junitxml=<owned>/task-2-runner-safety.xml`

**22 passed in13.56s** (command16.426s). Includes restrictive Windows owner SID/DACL, exclusive private-file creation, existing-database refusal, real PG18 guards, runner PID/path/database proof, mode/partition discovery and protocol validation.

## Migrations and permission invariants

The fresh migrated base readonly audit (`task-2-database-audit.json`) verifies LEGACY mode; exact catalog union113 codes /annotation81; converter91 implemented +22 manual-only. Final leaves: annotation `0063_merge_quotation_amendments_and_output`, IAM `0023_merge_quotation_amendments_and_project_groups`.

All five independent amendment definitions belong to ProjectQuote: request, review, direct apply, history adjustment and adjustment resolution. Clean base has zero users/groups/roles/bindings/scopes and zero direct/group/role/scope grants for these new permissions; definitions do not imply authorization. Existing main permission catalog is not reduced to a subset.

Final full JUnit explicitly confirms all four cases passed, none skipped: `test_pinned_main_upgrade_preserves_quote_facts_and_exact_permission_grants` (6.494s), both `test_upgrade_from_each_existing_branch_keeps_project_permissions_and_source_ids` parametrizations (staged-acceptance69.122s /granular-permissions69.090s), and `test_registration_is_idempotent_invalidates_previews_and_does_not_grant` (0.231s). These are fresh R5 results, not substituted R4/Task1 evidence. Main-to-merged migration checks preserve original quotation/signing/invoice/receipt facts, exact existing IDs and grants, and no automatic new grants; no applied historical migration is rewritten.

## Browser workflows and visual evidence

Current committed browser runner, fresh Task2 synthetic data:

- LEGACY: `uv run --project apps/erp-server python tests/e2e/run-project-e2e.py --mode LEGACY quotation-workflow.spec.ts monthly-attendance.spec.ts output-collection.spec.ts subproject-initiation.spec.ts project-groups.spec.ts` — **10 passed**, browser2.7m /command200.863s.
- GRANULAR: same runner with `--mode GRANULAR quotation-workflow.spec.ts quotation-amendments.spec.ts monthly-attendance.spec.ts output-collection.spec.ts subproject-initiation.spec.ts project-groups.spec.ts pmo-todos.spec.ts` — **14 passed**, browser4.6m /command320.363s.

No browser retries/skips. Both modes exercise quotation/signing, attendance full/sparse review, output backfill todo/notices, ordinary/child group approval/revocation and child initiation. GRANULAR adds amendment preview/review/direct/differences/conflict/late-preview/withdraw/revocation and PM/PMO todo flows. SUBPROJECT quotations confirmed with initiation remain read-only: no repricing/amendment/history-adjustment workflow is introduced, and child finance must not mount/query the forbidden adjustment entry. PM no-self-review, explicit direct-modify authority, independent permissions and sensitive-state cleanup remain protected by the merged tests.

61 actual screenshots are retained (LEGACY26,GRANULAR35), each with original/retained path, actual dimensions, byte size, mtime and SHA256. Manifests:

- `task-2-artifacts-LEGACY.json`: `72920f96a2b3a365816dc06729c17491c4d44dd54b11eae84b73db8e2517034f`.
- `task-2-artifacts-GRANULAR.json`: `ad4279407b4e0af2f7486e32d25eec5a500593af80c25d320c4400ecb7691dd1`.

All61 retained hashes/sizes independently verified (`task-2-artifact-integrity.json`). Personally inspected with `view_image`: LEGACY quote form desktop/mobile and attendance history desktop/submit mobile; GRANULAR preview, review, differences and refund desktop/mobile, plus internal-transfer mobile. Long names and before/after values remain readable; controls accessible, no root viewport overflow/unwanted overlay observed. At390px, wide financial tables scroll internally; not every column is simultaneously visible. Amendment browser assertions also enforce document width<=viewport. Controller separately inspected LEGACY signing desktop/mobile and child mobile. No blanket visual claim for every image/page.

Initial archival nesting exceeded Windows path length, without affecting source/test execution. Retained copies use flattened original-path hashes; originals preserved, all61 copies completed without replacement.

## Compatibility defects, RED/GREEN and invalidated attempts

Task2 made **test-fixture compatibility corrections only**, after reproducible failures and source-root-cause inspection. No runtime uniqueness/security/query-budget relaxation, test deletion/skip, catalog-subset assertion, historical migration edit, or API contract change.

| Commit / exact test file(s) | Evidence and smallest correction |
| --- | --- |
| `7c4f41b025c1d84d1310071bb7a8d4c2a12bc8ba` — `test_acceptance_v2.py`, `test_application_read_performance.py` |Exact3-node RED3failed30.08s; related3-file GREEN104passed63.52s. Foreign-project attachment clone gets a distinct name; two read-scope expected literals match Task1's intentional uninitiated `待立项项目` fixture. Exact422/scopes/query ceilings preserved. |
| `880428e4a0dd604a8e2127dfb3b2f0eee6256199` — `test_project_list_performance.py` |Full-file RED2failed13passed31.44s; covering4-file GREEN32passed44.94s. Two Project clone loops set name to new unique code; row counts, query ceilings and void projections unchanged. |
| `764ef8cc38582780db023217679c9d11724920b7` — `test_runtime_merge_v2_permissions.py` |Full-file RED1failed8passed27.18s; broad63-file/1511-node RED1failed1510passed6warnings748.96s, sole same local factory; affected-file GREEN9passed27.14s. Local name uses PK; intentional project/batch ID50000 collision and exact pending/handled/security assertions preserved. No redundant second1511 batch was claimed. |
| `21c1535bbe8d125c7728f82beb034dedd85168a5` — `test_project_v1_concurrency.py` |Full-file RED2failed4passed34.26s; complete exact573-node remaining tail1failed571passed1skip2warnings522.87s, sole known child-reassignment failure; covering5-file GREEN139passed72.70s. Four sequence projects get distinct names; two child race names differ from parent. Same-key/same-payload idempotency, exact0001..0004 numbering, real transaction barriers, one-success/409, locking and all assertions preserved. The formerly passing void-race case's same-name child caused a false-positive unrelated rejection; valid data restores its intended race. |

Static audits examined216 Python files/64 current Project constructors and cloning/loop patterns, preserved intentional duplicate/legacy tests, then followed factory callers. **Limitations matter:** the first static pass missed a repeated constant-name nested factory; constructor-only coverage then missed an imported service payload. The later service/API audit covers216 files,30 public creation/review/direct-initiation calls plus212 broad workflow POSTs across23files, and classifies intentional replay/rejection separately. Static scans are not acceptance substitutes. For the final pair, concrete RED trace messages are TypeError and failed all-dicts, not an IntegrityError naming the constraint; the duplicate-name409 root cause is established by payload/service-path inspection and corroborated by the names-only GREEN.

Independent scoped source reviews in `task-2-fixture-review.md` approve the combined five-file corrections with no Critical/Important/Minor findings in those deltas; phase4 covers21c1535 and139GREEN. This source-fix approval does not establish overall Task2 or whole-branch acceptance.

All failed full attempts remain separate, unchanged **NOT FINAL** artifacts:

| Attempt | Real outcome |
| --- | --- |
| R1 on212cbf8, `task-2-backend-full.*` |Three early fixture failures; controller-authorized exact-owned-PID stop after process/path proof, native-1,317.043s; interrupted around27% plus partial following line, no final total/JUnit. Exact own DB residue safely removed. |
| R2 on7c4f41b, `task-2-backend-final.*` |Despite historical basename `final`, **NOT FINAL**:1failed1365passed8warnings448.60s; project-list clone. |
| R3 on880428e, `task-2-backend-r3.*` |1failed1682passed8warnings641.93s; scoped-todo nested factory. |
| R4 on764ef8c, `task-2-backend-r4.*` |1failed2811passed2skipped8warnings1694.48s; service-payload sequence race. Failed-post manifest exactly matches its freeze. |

R4 JUnit prefix plus the exact remaining tail was Counter-compared with the original3387 ordered nodeids: no missing/extra/duplicates; combined failed-source statuses3382passed/2failed/3skipped (`task-2-r4-plus-tail-coverage.json`). This exhausted diagnosis before the final restart; it is not a replacement for the new full run. A first wrong diagnostic prefix came from confusing doubly-quiet collection summaries with ordered nodeids: attendance55passed59.37s, despite its historical `diagnostic-red` basename; it is not RED proof. Correct ordered collection then identified the actual failing nodes.

## Warnings, skips and known nonblocking issue

Final backend has exactly **three skips**: `tests.test_hr_browser::test_hr_display_real_http_browser[GRANULAR]` and `[LEGACY]` when `HR_BROWSER_E2E!=1`, reason `Explicit HR browser runner required`; `tests.test_sync_browser::test_sync_center_real_http_browser` when `ORG_SYNC_BROWSER_E2E!=1`, reason `需显式运行同步中心浏览器验收`. These are separate dedicated runners, not silent new exclusions. No PostgreSQL concurrency guard was skipped on the PG18 server.

Final backend's actual **eight warnings** are six pytest record_property/default-xunit2 compatibility notices and two third-party lark_oapi deprecations (utcfromtimestamp / no current event loop). Build main bundle826.30kB,gzip264.74kB exceeds Vite's default500kB advisory. No suppression, JUnit-family or threshold changes.

Browser logs retain3 LEGACY +6 GRANULAR `Project group execution interrupted` warnings. The strict synthetic group transport accepts only titles beginning `合成`; later ordinary quotation fixtures use other synthetic titles after configuration is enabled. That is the inferred trigger (production warning intentionally omits exception payload), not a proven successful real group operation. Group-specific scenarios pass; injected transport prevents real Feishu requests. No claim of real external Feishu/TOS verification.

**Known Minor M1, explicitly deferred by controller final triage:** previously invoiced100.00 acceptance amended to target0.00 can have PENDING billing and an OPEN adjustment. Billing capability advertises `can_complete_zero`, exposing “确认无需开票”; mutation correctly rejects409 while OPEN adjustment exists. Financial facts/security remain protected and a valid adjustment-resolution workflow exists. Cost is an avoidable rejected confirmation/modal until resolution, not a bypass. No runtime fix in this frozen scope; not fixed and not a zero-known-issues claim. Broad source review found no Critical/Important findings; final whole-branch approval remains the controller's responsibility.

## Evidence and handoff

All worker scripts, logs/native-exit JSON, JUnit, source/screenshot manifests and raw screenshots remain physically retained and Git-ignored under `.superpowers/sdd/2026-10-16-quotation-amendments-main-integration/` in this integration worktree; no old plan evidence directory accessed. The final tree has no tracked `.superpowers` files. Task1 merge `9e48958b1b56a261015dee34c99858d2fdd68424` accidentally tracked24 owned-plan evidence files; `a7e6c5159ea11352f290b5941a610be537c996ff` removed their tracking while preserving the physical evidence. Those objects remain in commit history: no history rewrite or physical evidence deletion. Task2's new raw evidence was not committed. Full worker record: `task-2-report.md`; last fix packet: `task-2-r5-fix-review-packet.md`. `task-2-final-proof.json` SHA256 `67670effc136db6f79416d7deb547bae8146268396e03a107d3a40515d40e3a0` derives actual R5 exit/JUnit, exact skip reasons, four migration cases, identical source manifests,61 intact screenshots and six absent owned DB names. File names containing `final` do not override the explicit invalidation labels above.

All Git commands use command-scoped trust for both exact main/worktree paths; commits use scoped `Drcheng71 <458369123@qq.com>` author. Only explicit intended test/report paths staged. The final mutation is this report-only commit; its delivery SHA and final clean-tree check are recorded in the worker report, without altering the validated runtime/test freeze. Owned-resource cleanup is complete. Parent performs final branch review and decides the authorized remote-main publication; no local deployment is included.
