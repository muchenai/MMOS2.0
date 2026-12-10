---
name: mmos-operating
description: Read MMOS operating dashboards, weekly reports, project cost-profit details, and manage weekly reports or operating sources.
---

Use `mmos-cli schema --domain operating --list` to inspect all operating commands and parameter constraints.

Use `mmos-cli operating +dashboard [--kind week|month|quarter|year|custom] [--selected-date YYYY-MM-DD] [--pm-id ID]` to fetch capabilities, dashboard analytics, pending issues, and unsubmitted weekly reports in one bounded command.

Reads (`operating:read`):
- Analytics: `operating dashboard read`, `operating summary`, `operating trend`, `operating comparison`, `operating comparison-periods`, `operating explanations`.
- Weekly reports & supervision: `operating capabilities`, `operating managers`, `operating issues`, `operating projects`, `operating reports list/weekly-groups/get`, `operating unsubmitted list/preview`.
- Sources & project cost-profit: `operating sources options/get`, `operating project cost-profit`, `operating project member-financial-summary`.

All monetary and numeric fields stay exact decimal strings; never coerce amounts with floating-point arithmetic. Respect `amount_permissions` and `null` financial fields when the employee lacks financial visibility.

Writes:
- Ordinary writes (`operating:write`, require `--idempotency-key`): `operating reports create`, `operating reports update`, `operating reports comment`.
- Session-confirmed sensitive writes (`operating:sources:write`): `operating.sources.rate.save` and `operating.sources.monthly-days.save` require `operation plan` -> ERP Session confirmation -> `operation execute`.
