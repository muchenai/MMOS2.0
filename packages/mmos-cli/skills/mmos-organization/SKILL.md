---
name: mmos-organization
description: Query and maintain MMOS companies, departments, positions, work locations, and company calendars.
---

Use `mmos-cli schema --domain organization --list` to inspect all organization structure and company calendar commands.

## Workflows & Permissions

1. **Read structure & options**: `org.company.list`, `org.department.list`, `org.department.options`, `org.position.list`, `org.structure.position-options`, `org.structure.manager-options`, `org.work-location.list`, `org.calendar.list`, `org.calendar.annual.preview`, and `org.calendar.sync-policy.get`.
2. **Ordinary writes (with `--idempotency-key`)**:
   - Companies, departments, positions, and work locations: `org.company.create/update`, `org.department.create/update`, `org.position.create/update`, `org.structure.department.create/update`, `org.structure.position.create/update`, `org.work-location.create/update`.
   - Daily/batch calendar edits: `org.calendar.save`, `org.calendar.batch-save`.
   - Note: `org.work-location.create` requires a UUID `idempotency_key` matching `--idempotency-key`.
3. **High-risk Session-confirmed operations (`confirmation_mode="session"`)**:
   - `org.structure.department.delete`, `org.structure.position.delete`, `org.work-location.delete`, `org.structure.department-initialization`, `org.calendar.annual.apply`, and `org.calendar.sync-policy.save` require `operation plan` -> ERP Session confirmation -> `operation execute`.
   - Always pass the exact `expected_version` / `version` from a fresh read.
