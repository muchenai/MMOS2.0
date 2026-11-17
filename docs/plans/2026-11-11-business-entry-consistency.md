# Business entry consistency

Scope: the same action should open the same complete editor/reviewer, expose the same available actions and validation, and have the same success outcome. Project preselection, selected date ranges, role permissions and historical workflow versions remain meaningful context.

## Canonical actions

| Action | Entries | Canonical surface / boundary |
|---|---|---|
| Quotation create/edit | Quotation list, project detail, trial result | Full `/quotations/:projectId` page; old `/edit` redirects. Submission stays in detail; explicit return retains source and list filters. |
| Output source | Output collection, output detail, project documents, trial | Shared complete configuration modal: source summary, saved validation time, mapping, save and disable. |
| Management document | Project documents, startup todo | Dedicated management modal, preserving confirmation, version conflict recovery and unsaved changes. Output configuration is a separate action. Both startup conditions still apply. |
| Output synchronization | Output collection/detail, project statistics | Shared modal and accepted-task feedback. Explicit date ranges remain entry context. |
| Acceptance creation | Project header, project acceptance list, acceptance management | Shared V2 editor and complete authorized project context; project selection precedes editor without nested modal. Historical records retain their own workflow version. |
| Acceptance review V2 | Acceptance detail, approval todo | Shared complete review modal and decision validation. Todo retains submitted snapshot and task endpoint/identity; detail retains acceptance endpoint/identity. |
| Trial result / retrospective | Trial list/detail | Shared TrialActions; same success handling with quotation access check. |
| Ordinary initiation | Requirement, application list | Shared application/picker; PM claiming and PMO creation are distinct role actions. |
| Subproject initiation | Main project, application entry | Shared SubprojectCreate; parent preselection is context. |
| Signing | Signing todo, project | Shared project signing editor. |
| Invoicing / receipt | Finance ledger, project finance | Shared finance editors; project read-only scope and finance processing permissions remain distinct. |
| HR | People, changes, approval links | Shared detail/approval routes; no duplicate mutation editor identified. |
| Customer | Contacts, project customer assignment | Contact identity CRUD and project assignment are different actions; company editor is shared. |
| Todo / notification | Workbench, notification center | Route launchers retain canonical destinations; notification read/unread remains independent. |

## Verification

`pnpm verify:static`, `pnpm typecheck` and `pnpm build:web` passed. Focused regressions covered quotation/navigation, trial results, output source/synchronization/startup and acceptance/todo actions. Synthetic Playwright passed seven scenarios across desktop/mobile quotation and acceptance entries, four source entries and three synchronization entries. Every business API request was intercepted; this is not a claim of live role-by-role submission.

The full Vitest suite was started, then stopped to avoid blocking this bounded change on the unrelated large suite. Its partial log includes the previously documented 18 granular settlement failures and additional failures outside the focused checks that were not independently reproduced on the baseline; no full-suite pass or remote CI pass is claimed. Two project-layout assertions tied to the old combined document modal are updated with this change.

Independent review identified source-control locking while the statistic basis is dirty, and loss of the authorized startup output link/file projection for users without configuration-read permission. Both were fixed, covered by 81 passing focused tests, and independently re-reviewed as addressed with no new actionable findings. A quotation round-trip origin regression was separately reproduced, fixed, and independently re-reviewed.

No backend schema/API or approval policy changed. No commits, merge, push, deployment or business-data writes were performed. Trial detail's existing DTO supplies only project ID, so that source modal retains an ID label; other callers retain their available project code/name. Source fields, validation summary and permitted operations share the same component.
