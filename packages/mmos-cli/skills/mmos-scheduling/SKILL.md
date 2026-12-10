---
name: mmos-scheduling
description: Read and execute MMOS subprojects, personnel scheduling, project personnel, external people, incentive plans, contracts, startup, and notifications.
---

Use `mmos-cli schema --domain execution --list` to inspect all project execution commands.

Subprojects:
- Reads (`subproject:read`): `subproject field-options`, `subproject parent-options`, `subproject inheritance --parent-id ID` (retrieves current `parent_version` and `inheritance_token`), and `project children --project-id ID`.
- Session-confirmed writes: `subproject.application.save` (`subproject:write`), `subproject.application.submit` (`subproject:submit`), `subproject.application.direct-initiate` (`subproject:direct-initiate`), `subproject.application.withdraw` (`subproject:withdraw`). Always supply fresh `parent_version` and `inheritance_token` from `subproject inheritance`.

Personnel Scheduling & Roster:
- Reads: `scheduling workspace`, `scheduling rows`, `scheduling todo-counts` (`scheduling:read`); `project personnel list/summary`, `project recruitment-demands` (`project:personnel:read`).
- Writes: `scheduling notice retry` (`scheduling:write`) and Session-confirmed `scheduling.action` (`scheduling:action`) for assignment confirmation, transfer, borrowing, and return.

External People & Incentive Plans:
- External people reads (`external-person:read`): `external-person list/get/facts/reconcile-capabilities`.
- External people Session-confirmed writes (`external-person:manage`): `external-person.verify`, `external-person.link`, `external-person.split`, `external-person.project-conflict`, `external-person.reconcile`.
- Incentive plans: `incentive-plan list/unmatched/get/association-options` (`incentive-plan:read`) and Session-confirmed `incentive-plan.associate` (`incentive-plan:associate`).

Project Contracts, Startup & Notifications:
- Contracts (`project:contract:read`): `project contract list/filter-options/summary/get`, binary download `project contract attachment download --contract-id ID --attachment-id ID --output PATH`, and retry `project contract attachment retry` (`project:contract:write`).
- Startup (`project:read` / `project:write`): `project startup get/submit-link/submit-documents/retry`, `project work-items list`.
- Notifications & Reminders: `notification list/unread-count/read/read-all`, `project notification list/read`, `reminder list/unread-count/read/read-all`.
