# SDD ledger — plan: docs/superpowers/plans/2026-10-16-quotation-amendments-main-integration.md

| Task/pair | Producer and consumer | Preflight finding |
| --- | --- | --- |
| 1 | Merge, targeted tests, reviewed commit | Coherent; retain both histories and append migrations. |
| 2 | Frozen tree full acceptance and report | Coherent; cannot substitute original feature acceptance. |
| 1 / 2 | Reviewed source and generated client -> frozen tests and report | Shared source ownership is sequential, no parallel writes. |

Task 1: pending; base 5401065555e0d2749a699e9b916bf1ea3ba12f61; feature 5367160ce4de2093f96ebd37fa8f78a0f6dfb184.
Task 1: dispatched /root/quotation_main_integration (gpt-6.1-sol high), source implementation ownership exclusive.
Ruling: Preserve main read-only SUBPROJECT quotation boundary in new amendment capabilities and backend writes — upstream read compatibility and all-child-write-path tests explicitly require initiation-confirmed child quotes not enter standalone quotation workflows; feature predates child projects — cost if wrong: child quote amendments remain unavailable until separately designed rather than unintentionally bypassing child initiation review.
User confirmed async choice: update remote main after isolated verification; do not move current local main checkout, business database or live services.
