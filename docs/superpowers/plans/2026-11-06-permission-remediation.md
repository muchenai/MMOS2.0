# Permission audit remediation implementation plan

> Agentic workers: use subagent-driven-development; user approved audit recommendations on 2026-11-06.

Goal: make configured permissions match runtime decisions and decouple high-impact business operations without automatically enlarging existing access.
Architecture: retain IAM bindings/scopes/deny-first evaluator and domain ownership. Add registered operations and explicit conversion using source scopes, never grant by role name. No business database mutations or deployment during development.
Stack: Django 5.2/Ninja/PostgreSQL18, React19/TypeScript/AntD.
Spec: approved audit in chat; concrete constraints below.

## Constraints and pending business choices
- Fix assigned explanation with truthful conditional representation; object authorization remains authoritative. Do not collapse assigned deny to global deny or permit unrelated objects.
- Remove computed all_except_self from configurable catalogue scopes. Computed all minus self remains supported.
- Pending operations cannot be newly selected/granted; preserve pre-existing records read-only.
- Every permission split needs model Permission registration, immutable migration(s), API capabilities, frontend gates, ordinary-user negative tests, and explicit migration preview preserving scope/effect/time.
- Preserve legacy-mode behavior until explicit cutover. No grant migration on application startup.
- Company/global and PM/PA scope semantics must be displayed, not silently changed.
- Await user choice for monetary field permissions and delegated permission administration. Do not assume authorization to expand powers or conceal previously visible data.
- Project-specific/company scopes require a complete object-scope design; do not merely add dropdown options to existing string evaluator. Inventory and honest explanations are safe independently.

## Tasks
1. Correct assigned effective explanation/capability; remove configurable computed scope; disable newly selecting pending operations; targeted regressions.
2. Split customer view/create/edit/set_status/delete, backend and UI including direct API rejection; keep narrow customer pickers.
3. Split operating source administration into external rates/customer month days/company calendar, and cash entry creation/association; independent frontend/backend checks.
4. Separate V7 quotation operator qualification from PMO initiation rights; preserve old eligibility through explicit reviewed conversion.
5. Independent external people read and identity operations; signing implicit grants accurately explained; company boundary and dependency metadata.
6. Central remediation conversion/registration and permission explanations; user choices for sensitive fields/delegated admin; complete tests/contracts.
7. Reconcile with main, targeted backend/frontend checks and browser validation, provide deployment/conversion runbook; do not merge or deploy until requested.

## Ownership
Root owns permission_catalog.py, migrations, generated contracts/client, conversion and integration, plan.
Task implementers avoid these shared files and report exact registration/dependency requirements for root integration. All work in current isolated branch.

## Confirmed decisions
- User chose three monetary read permissions preserving old scope via explicit conversion.
- Delegated authorization administrators excluded this batch; superuser-only publishing retained, explanation improved.
- User explicitly chose to keep existing project scope runtime and explain semantics this batch. Named-project and department-project scopes are a separately designed next batch.
