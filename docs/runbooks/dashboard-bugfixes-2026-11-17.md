# Dashboard fixes: BUG-DASH-001–003

## Behavior

- Project pricing controls use the current project response's independent rate/month-day capabilities. Legacy comprehensive source maintenance is no longer an extra UI gate. Backend scope and mutation checks remain authoritative.
- Successful quotation, management document and effective output configuration determine startup. Signing remains an independent PMO task, including after the project starts. First-start time and transition history remain idempotent.
- New requirements reject inactive customers after the shared structure lock and customer row lock. Already successful idempotent requests replay normally; editing existing requirements is unchanged. The create page clears a rejected customer, refreshes choices, and preserves all other input.

## Historical waiting projects

Use the existing read-only command after deploying the fix:

```powershell
python manage.py reconcile_project_signing
python manage.py reconcile_project_signing --project-id <project-id>
```

Without `--apply`, this produces a report and does not change business records. Review `items` and `ready_to_start`; incomplete, paused, cancelled and ended projects must not be started. This command also checks historical signing evidence, so its `--apply` mode is not a startup-only repair: review those effects separately before any authorized application. Startup uses the existing `evaluate_project_startup` service, which rechecks locked current state and records the normal transition. Never update project statuses directly or invent a past first-start timestamp.

No production scan or data correction was executed in this development task. No migration or API contract change is needed. Development baseline: 37fcd58a on codex/develop; existing unrelated changes preserved.

## Verification

- Original defects reproduced by failing tests before fixes.
- 47 backend regression tests passed for creation/concurrency/replay, startup and signing reconciliation.
- 93 frontend regression tests passed for pricing, project detail and requirements.
- Internal browser used the synthetic `src/test/browser/dashboard-fixes.html` harness on a separate local Vite port: rate editor available, monthly controls withheld, disabled customer rejected and form contents preserved. This is not a live business-data or production browser acceptance.
- Python static checks, ESLint and TypeScript passed; Django system and migration checks recorded with the task results.
- Existing project detail test fixture updated to current personnel source/group contract; no personnel product code changed.

## Broader verification limit

The additional operating permission/source-maintenance run had 15 passes and 5 failures. An archived, unmodified HEAD (37fcd58a) reproduces the same five failures with the same owned test environment. Two require a registry seed removed by transaction-test flush; three cash permission assertions reflect older authorization expectations. These are outside BUG-DASH-001–003; no full-suite pass is claimed. Logs: scratch-dash-baseline.log. No production database was used.

Django check: zero issues. Migration drift: No changes detected. Independent read-only review found no actionable scope escalation or startup regression.
