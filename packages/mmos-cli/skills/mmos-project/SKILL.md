---
name: mmos-project
description: Read visible MMOS projects.
---

Read `mmos-cli schema project.list` and `mmos-cli schema project.get` before constructing parameters.
Use `mmos-cli project list --limit 50 --page-all --max-pages 10` for a bounded query.
Use `mmos-cli project get --id ID` for details. Preserve null values, versions, project_type, parent and non_applicable_stages.
Inspect truncated and the exit code before treating results as complete.
