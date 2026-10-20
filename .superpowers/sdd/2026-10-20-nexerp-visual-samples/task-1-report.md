# Task 1 — NexERP visual samples

Implemented in the isolated `codex/pearl-blue-ui` worktree from `d17f800`. The reference image was inspected directly. Task 1 changes presentation and synthetic acceptance fixtures only; Task 2 preview server configuration remains the controller's work.

## Result and scope

- Shell: a non-interactive, aria-hidden absolute atmosphere layer supplies restrained ice-blue/cyan light across the canvas. Sidebar uses a pearl-to-blue surface; the top bar has diagonal translucent ribbons that reveal once over 900ms using opacity only. Reduced motion disables the animation while preserving the complete static visual. No animation loop, transform, blur, canvas, new assets or new dependency.
- Navigation: existing permission-derived hierarchy, keys and labels receive consistent outlined Ant Design icons. Selected items use a restrained blue gradient and white text. Calculated white contrast is 5.748:1 at `#245DDA` and 4.691:1 at the brighter `#3070DC`; the new browser test checks both actual computed gradient stops, rather than a flat fallback color.
- Project master: title marker, contiguous filter/list workspace, blue-white header, subtle row borders, luminous surface and pagination. Existing columns, row navigation, horizontal table scrolling, controls and data semantics remain intact.
- Quotation todo: `.quotation-todo-workspace` scopes white reading material and a distinct light-blue decision panel to real quotation review. `ReviewWorkspace` gains only optional `className?: string`, default empty. No signing fields, validation, event handler or business payload changed. Compact approve remains in the 1366×768 viewport; signing review stays naturally document-scrollable.
- All added decorative colors/gradients/shadows are centralized under `pearlBlueTokens.atmosphere` and emitted by `ThemeVariables`.

## Test-first evidence

Read existing AppShell/navigation/theme/project-list/todo unit tests and interface-foundation/approval-reading browser tests before implementation. Added real-component browser tests and HTTP fixtures first.

RED command (before production edits):

```powershell
$env:E2E_BASE_URL='http://127.0.0.1:4186'
pnpm --filter @mmos/e2e exec playwright test specs/nexerp-samples.spec.ts --reporter=line --workers=2
```

Observed **4 failed**, with the intended missing `.erp-atmosphere`, `.erp-topbar-ribbons` and `.quotation-todo-workspace` expectations. No test timeout/retry was increased. Computed CSS is checked in Chromium, not JSDOM.

The controller additionally requested the approved one-shot ribbon entry before commit. Added normal-motion name/one-iteration/≤1.2s assertions first, then ran the same spec with `--grep 'layered shell'`: **1 failed**, expected `erp-ribbon-reveal`, received `none`. Added the 900ms opacity-only reveal afterward; the existing reduced-motion test still requires `animation-name: none`.

Final GREEN command:

```powershell
$env:E2E_BASE_URL='http://127.0.0.1:4186'
pnpm --filter @mmos/e2e exec playwright test specs/nexerp-samples.spec.ts specs/interface-foundation.spec.ts specs/approval-reading-layout.spec.ts --reporter=line --workers=2 --output=test-results/nexerp-task1
```

Observed **11 passed (12.0s)** on the final run including the 900ms ribbon entry: new samples 4, existing interface foundation 3, existing approval reading 4. New coverage includes decorative aria/pointer/absolute positioning, one-shot entry and reduced-motion disablement, actual gradient contrast, project filter candidate and date portals, column dialog, keyboard personal menu and skip link, mobile navigation, row destination, 390/320 reflow, precise quotation values, signing upload control and original return/approve validation.

Existing interface-foundation pure-color/sidebar and shadow expectations were updated only for the approved visual design. All original interaction and business assertions remain. Navigation tests now compare key/label projections or object subsets where the new decorative icon is additive; original allowed-route/denied-route and order assertions are retained.

## Other verification

```powershell
pnpm --filter @mmos/web-admin exec vitest run src/app/navigation.test.tsx src/app/AppShell.test.tsx src/app/PearlBlueTheme.test.tsx src/features/todos/TodoPage.test.tsx src/features/projects/ProjectList.test.tsx
pnpm typecheck
pnpm verify:static
pnpm build:web
git diff --check
```

- Vitest: **5 files, 50 tests passed**. First implementation run exposed three old whole-object assertions that included new icon properties; projecting only the original key/label contract resolved those without removing business assertions.
- TypeScript: passed for API client, shared UI and web admin.
- Static checks: locked Ruff scope/format plus shared UI/web ESLint passed.
- Production web build: passed. Vite retains a >500 kB chunk size warning; no bundle dependency changes were introduced.
- Diff whitespace check passed. Git reports only expected LF-to-CRLF normalization notices for palette/ThemeVariables.
- Vitest retains the pre-existing JSDOM `Not implemented: navigation to another Document` output when the real breadcrumb modified-click test leaves browser navigation intact. No assertion failed.
- Chromium runner emits existing `NO_COLOR`/`FORCE_COLOR` environment warnings.

Tooling correction: the first attempt used `pnpm --filter @mmos/e2e test -- ...`, whose Python wrapper ignores test-name arguments and started the 69-test smoke run. It was interrupted as soon as detected, after observing the dummy-proxy approval callback error. It is **not** reported as a passing or complete smoke run. All subsequent commands invoke Playwright directly and target only mocked browser specs. The isolated 4186 server still points at the intentionally dead `127.0.0.1:9` proxy; no real backend/database, 4175/8080 server or other worktree was used.

## Reusable fixture contract

`tests/e2e/fixtures/nexerp-preview.ts` exports `nexerpPreviewResponses: Record<string, unknown>` with exact API pathname keys. It imports only existing test data/types transitively; no Playwright/browser tool imports and no production module consumes this table.

- `/api/v1/iam/session`
- `/api/v1/annotation-projects/capabilities`
- `/api/v1/approvals/todos/count` and `/api/v1/approvals/todos`
- `/api/v1/approvals/todos/5` (compact quotation), `/api/v1/approvals/todos/6` (signing required)
- `/api/v1/annotation-projects/projects`, `/api/v1/annotation-projects/projects/12`
- `/api/v1/annotation-projects/projects/filter-options/customer`, `/pm`, `/risk`, `/security`

Names, codes, dates and count are synthetic acceptance content. Security examples use current L1–L3 values. The existing `businessType` catalog is intentionally empty: meaningful free-text task types remain neutral; production semantic mappings were not changed to manufacture colors. The quotation submission component also preserves its existing neutral ValueTag presentation.

## Screenshots and visual review

Saved independently of prior Pearl evidence under `scratch/nexerp-samples/task1/`:

- `projects-desktop.png` (1366×768), `projects-390.png`, `projects-320.png`
- `quotation-compact-desktop.png` (1366px full-page), `quotation-compact-390.png`, `quotation-compact-320.png`
- `quotation-signing-desktop.png` (1366px full-page), `quotation-signing-390.png`, `quotation-signing-320.png`
- `projects-reduced-motion.png` (1280px, expanded filters and keyboard focus)

Direct visual inspection covered desktop project and both quotation states, 390/320 project list, 320 signing form and reduced-motion expanded filters. Background and ribbons are visibly separate from reading surfaces. Button labels and focus rings remain legible; the narrow project table retains its intentional internal horizontal scrolling, including fixed identifying columns. No document-level horizontal overflow at 390/320. Long signing form and handling controls are reachable by natural page scrolling. Screenshots are scratch artifacts, not committed binary assets.

## Changed files

- `packages/ui/src/theme/palette.ts`
- `packages/ui/src/theme/ThemeVariables.tsx`
- `packages/ui/src/theme/atmosphere.css` (new)
- `packages/ui/src/layout/AppShell.tsx`
- `packages/ui/src/styles.css`
- `packages/ui/src/pages/ReviewWorkspace.tsx`
- `apps/web-admin/src/app/navigation.tsx`
- `apps/web-admin/src/app/navigation.test.tsx`
- `apps/web-admin/src/features/projects/project-list.css`
- `apps/web-admin/src/features/quotations/quotations.css`
- `apps/web-admin/src/features/todos/TodoPage.tsx` (display class only)
- `tests/e2e/fixtures/nexerp-preview.ts` (new)
- `tests/e2e/specs/nexerp-samples.spec.ts` (new)
- `tests/e2e/specs/interface-foundation.spec.ts`
- this report

Self-review verified no API/client contract, route, permission, event/request logic, signing/upload behavior, dependency/lockfile or backend changes. Independent review belongs to the controller after this task commit. This report asserts local scoped verification only: no fresh full 1007-test run, no remote CI run, no push/merge/deploy.
