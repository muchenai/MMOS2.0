# Pearl Blue UI delivery evidence

Status: Task 1 foundation and Task 2 module rollout implemented. Final whole-frontend, complete smoke, isolated real-HTTP workflows and independent review are pending controller verification. This document does not certify complete business workflows or production integration.

## Visual source and scope

`packages/ui/src/theme/palette.ts` owns colors, spacing, radii and shadows. `ThemeVariables` exposes global `--mmos-*` and `--status-*` variables to ordinary content and body portals; `enterpriseTheme` supplies the same values to Ant Design. Module CSS consumes those variables without defining a second palette.

Task 2 changes eight production files: `app/styles.css`, `features/attendance/attendance.css`, `features/output-attendance/workspace.css`, `features/project-groups/project-groups.css`, `features/projects/application-detail.css`, `features/projects/detail/project-detail.css`, and the inline styles in `features/settlement/FinanceEditor.tsx` / `AcceptanceFormFields.tsx` (all under `apps/web-admin/src`). The JSX differences are style values only. Project stage labels and legends now have a 12px minimum, with the existing local horizontal scrolling retained. No field, event, route, permission, API, dependency or backend change is included.

## Page-family mapping

“Inherited” means inspected shared-component/token use, not browser acceptance. Evidence below refers only to Task 2; Task 1 and controller evidence are tracked separately.

| Page family | Shared visual surfaces / specific changes | Task 2 browser evidence |
| --- | --- | --- |
| Login and global navigation | AppShell/ConfigProvider; login-card shadow now consumes overlay token | Mobile navigation on `/people` at 375px; authenticated desktop selected menu at 1440/1280/1024. Login itself not visited in Task 2 |
| Workspace, account, settings, system | Shared page templates, cards, descriptions and global theme | Inherited; not visited in Task 2 |
| Requirements list/create/detail | EntityListPage/ObjectDetailPage; existing app CSS consumes tokens | Inherited; not visited in Task 2 |
| Applications / subprojects | ReviewWorkspace and application CSS; inherited-field surface now uses subtle/border/radius tokens | Inherited; no application browser visit in Task 2 |
| Projects list/detail/stages | Shared list / project-list CSS; detail control radii, hover border, stage font changes | `/projects/12` at 375px: stage labels ≥12px and no document overflow. Other project routes not visited in Task 2 |
| Trials | Shared list/detail/review surfaces | Inherited; not visited in Task 2 |
| Quotations and adjustments | Existing quotations CSS and shared commercial/review surfaces already consume theme tokens | Inherited; not visited in Task 2 |
| Output and attendance | Output workspace border/background/tab/text/radius/shadow tokens; attendance native select tokens | `/output-attendance` output collection tab at all matrix widths. Attendance tab, editing and submissions not visited |
| Acceptance | Shared commercial surfaces; missing-evidence text now uses semantic red token | Targeted component tests; no browser acceptance visit |
| Invoices / receipts / customers | Shared commercial surfaces; FinanceEditor allocation border/radius tokens | `/finance/customers` at all matrix widths, plus new-customer modal at five standard widths. Invoice/receipt browser workflows pending |
| People, HR approvals, personnel changes | EntityListPage, SummaryCards, FilterPanel, Table; person-links CSS already uses shared variables | `/people` and `/hr-approvals/transfer` at all matrix widths. Person detail, other approval types and changes not visited |
| Organization and directory sync | Shared list/filter/table/modal surfaces | `/directory-sync` at all matrix widths with explicit unconfigured empty state. Organization, configured previews and imports not visited |
| Permissions, audit, todos, project-group settings | Shared list/table/status surfaces; project-group headings/notes now use tokens | `/permissions` roles empty state and `/audit` populated table at all matrix widths. Todos, permission mutations and settings page not visited |

## Browser matrix and artifacts

`tests/e2e/specs/pearl-blue.spec.ts` uses real production routes/components and `tests/e2e/fixtures/pearl-blue.ts` intercepts HTTP. Only configured GET responses are allowed. Unconfigured API calls and all writes return 599 and are recorded; external-origin HTTP is aborted and recorded. Every case asserts no unexpected request and no page error. No Feishu, TOS or business database is used.

- Seven page routes in the table above: 1440, 1280, 1024, 390, 375 and 720 CSS px, each with screenshot, no document overflow, title and representative body-text contrast ≥4.5:1. The 720px case represents the effective reflow width of 1440px at 200%; browser UI zoom itself was not exercised.
- Five standard widths: actual primary-button and desktop selected-menu computed contrast; white body-mounted customer Modal, output Select and single HR DateInput popup; horizontal and vertical bounds within the viewport. Modal internal forward/backward keyboard navigation and post-close keyboard continuation are checked. Select and date Escape retain input focus.
- 375px only: keyboard focus outline on mobile navigation trigger, Enter opening, Escape closing/focus return, selected-menu contrast, actual reduced-motion media match and near-zero computed transition duration. This is not reduced-motion verification of every page or animation.
- Output-specific old purple tab and project-specific small stage labels are directly covered by regression tests.

Generated screenshots are under `tests/e2e/test-results/smoke/pearl-blue-*`; a preserved Task 2 copy is under ignored `scratch/pearl-blue/modules/`. Representative names: `family-375.png`, `family-1440.png`, `family-720.png`, `modal-375.png`, `calendar-375.png`, `mobile-menu-375.png`. These are captured evidence, not pixel-baseline snapshot comparisons. Task 2 visually inspected the output mobile layout, HR calendar, mobile menu and customer modal images.

## Known focus limitation

The existing customer form conditionally mounts `MasterForm` and cancels by `setEdit(undefined)` (`MasterDataPage.tsx`, unchanged from `cadcd3f`). Closing the customer Modal did not restore its trigger focus in the diagnostic browser run. Continuous Tab past the modal's last control also exposed a boundary case where `document.activeElement` became BODY. The lockfile's existing Ant Design / rc-dialog dependencies were inspected; no dependency was upgraded by this task. The internal keyboard path and ability to continue navigating after cancel pass, but complete modal focus trapping and automatic focus return are not certified or fixed here. This issue needs a separate UI interaction change and review.

## Task 2 verification

| Check | Result |
| --- | --- |
| Regression RED before production changes | 2/2 failed as intended: output tab `rgb(102,85,213)` instead of blue; compact project labels below 12px |
| New browser specification, isolated frontend 4186 | 15/15 passed; final targeted run ~21s |
| Targeted Vitest | 57/57 passed in five files: OutputAttendancePage, AcceptanceV2, Settlement, ProjectFinance, ProjectGroups |
| Workspace ESLint | `pnpm lint` passed |
| Workspace TypeScript | `pnpm typecheck` passed |
| New E2E TypeScript | Explicit `tsc --noEmit` with ES2022 / Bundler / react-jsx / node types passed for both new files |
| Shared static gate | `pnpm verify:static` passed (locked Ruff checks/format plus workspace ESLint) |
| Scope / whitespace | `git diff --check` passed; production diff is CSS plus two inline style-only changes |

Full `pnpm test:web`, `pnpm build:web`, complete existing smoke and isolated real-HTTP project/finance/upload workflows remain controller gates. No remote CI, real SSO, real file storage or deployment result is claimed.

## Controller final gates

Pending: fixed-revision full frontend verification; existing full smoke; selected isolated real-HTTP workflows; independent review; final artifact paths, bundle warnings and disposition of the known focus limitation. Append exact commands, versions and results here after execution.
