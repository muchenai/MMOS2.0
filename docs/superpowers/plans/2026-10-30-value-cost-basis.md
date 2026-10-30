# Separate revenue and cost operands

**Goal:** Revenue uses effective quantity/settlement hours; costs use attendance hours/output quantity under independent personnel cost rates. Clarify system and manual revenue quantities throughout the UI.

**Architecture:** Reuse ProjectOutputFact numeric columns and OperatingExternalRate's effective-dated cost method. Keep customer quote pricing separate. All calculation and display projections share the same operands; version published results with a new BASELINE. No schema migration or source-data rewrite is needed.

**Tech stack:** Existing Django/Ninja/PostgreSQL, React/TypeScript/Ant Design.

**Spec:** User-approved design in this conversation, 2026-10-30.

**Delivery status:** Implemented and applied to the main runtime workspace on 2026-10-30. Local (4185/8092), LAN (4175/8085), and the project calculation worker use the same V7 formula baseline. The existing published report recalculated successfully with matching desired/calculated version 56. Hashes of all 448 source facts and the manual report inputs remained identical before and after deployment. No database schema migration was needed; a database backup was taken before recalculation. Deployment preceded Git submission; committing, merging and pushing follow the user's separate requests.

**Verification:** Related operating backend tests passed in disposable PostgreSQL 18/Redis services; Django system check and migration drift check passed. Frontend targeted report/rate/cost tests, TypeScript, repository static checks and production build passed. Signed-in local UI confirms quantity source/units and independent attendance cost rows. Main's three pre-existing period-label edits were preserved. No claim of remote CI verification.

**Configuration boundary:** Missing external billing categories or cost rates remain explicit configuration issues; no values were invented and no source facts were resynchronized.

## Constraints

- Internal and trial cost = attendance hours × position hourly cost.
- External piece cost = output quantity × external rate; external hourly cost = attendance hours × external rate.
- Revenue piece quantity = effective quantity for internal and external records. Keep existing eligible-work-type and trial exclusions.
- Manual checked quantity overrides revenue only; blank falls back, explicit zero remains zero, monthly checked quantity is person-months while system reference is hours.
- Cost rates are selected by project, external category and business date, never by customer quote. Same-date ambiguous methods fail visibly. Historic daily/monthly rates retain their former hourly-unit meaning; new entries offer only piece/hourly methods.
- Missing columns and malformed values are not silently converted to zero. Existing observed blank numeric cells remain zero.
- No changes to approval, identity/permissions, business source rows, tax policy, monthly allocation, or double-counting trial costs.
- Preserve the three unrelated main-workspace period-label edits. Development occurs in value-cost-basis worktree before applying tested files to main runtime.

## Task 1 — calculation and independent cost rates

Files: aggregation.py, sources.py (source construction only), source_maintenance.py, new external_cost_rates.py; tests/test_operating_cost_basis.py and test_external_cost_rates_db.py.

- [x] Write and run failing tests with effective=9, output=12, qc_passed=7, attendance=8, settlement=6, unit cost=2. Piece revenue uses 9, piece cost uses 12; customer hourly pricing must not select hourly cost if the personnel cost rate is piecework.
- [x] Add OutputInput.output_quantity, cost_pricing_method, cost_rate_issue. Select one latest eligible cost-rate record; expose missing/ambiguous selection through cost issues only.
- [x] Validate rate writes with existing locks/version checks; reject new same-day conflicting cost methods, allow later-date method changes. Preserve valid historic updates.
- [x] Run pure arithmetic and isolated PostgreSQL source-maintenance/source-resolution tests.

## Task 2 — transparent cost and revenue projections

Files: new cost_basis.py; calculation_detail.py, cost_detail.py, operations_schemas.py, project_cost_schemas.py, recalculation.py, numeric_policy.py; tests/test_operating_cost_basis_projection.py.

- [x] Add shared cost_basis_projection with method, source field, quantity, unit and unit-price metadata.
- [x] Verify an external piece row exposes output_quantity and an internal/trial row exposes attendance_hours; missing selection exposes null rather than inferred customer pricing.
- [x] Attach identical metadata to weekly and project cost rows. Extend additive nullable DTOs and regenerate OpenAPI/API client.
- [x] Bump BASELINE once, retain existing invalidation/recalculation and snapshot evidence. Update issue labels for cost method/rate ambiguity.

## Task 3 — weekly report and rate UI

Files: weekly list/detail/preview/supplement, WeeklyCalculation, ProjectPricingSettings, project cost details, related targeted tests.

- [x] Rename columns to system revenue billing quantity and manually confirmed billing quantity, display correct field and unit.
- [x] Show selected revenue basis without changing manual-entry protocol or forcing incomplete results to look complete.
- [x] Display true cost method/operand/unit price in cost rows, including mixed customer/personnel pricing.
- [x] Restrict new cost rates to piece/hourly, explicitly identify legacy hourly-unit rows; preserve permission handling and version conflicts.
- [x] Verify blank vs zero, monthly units, trial zero revenue and cross-priced cost details.

## Task 4 — verification and runtime update

- [x] Run Ruff, targeted pytest in owned disposable PG18/Redis8, Django check/migration drift, ESLint, TypeScript, Vitest and frontend build. Regenerate contracts with pnpm api-client:generate.
- [x] Inspect the actual main diff before copying only verified task files; keep user edits intact. Do not commit/push without a later explicit request.
- [x] Back up business DB before recalculating versioned stored results; retain snapshots/source facts/manual entries. Switch the project worker to the verified main source so it cannot publish old formulas after HTTP update.
- [x] Refresh local and LAN frontends/backends from main, verify readiness and real signed-in UI, and report actual source/config gaps without fabricating rates.
