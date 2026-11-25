# Project Incentive Approval Code Configuration Switch Implementation Plan

> **For agentic workers:** Use the existing project test workflow and verify each task before integration.

**Goal:** Allow the project incentive Feishu approval definition to switch through configuration while preserving the formal approval as the default.

**Architecture:** Keep the existing formal definition as the source-compatible default, expose a single Django setting for the active definition, and make the project incentive client and source configuration use that setting. The websocket and job paths already consume the persisted source approval code, so they remain unchanged.

**Tech Stack:** Django settings, Python 3.13, Pytest, httpx MockTransport, Docker Compose runtime configuration.

## Global Constraints

- Do not change the persisted model schema or approval form mapping.
- Do not enable project incentive synchronization by default.
- Do not write credentials or tokens into source control or logs.

### Task 1: Add regression coverage

**Files:**
- Modify: `apps/erp-server/tests/test_project_incentive_source.py`
- Modify: `apps/erp-server/tests/test_project_incentive_jobs.py`

- [ ] Add tests that configure `PROJECT_INCENTIVE_APPROVAL_CODE` and verify normalization, Feishu list requests, and source validation use it.
- [ ] Run the focused tests and confirm the new tests fail against the hard-coded implementation.

### Task 2: Use the configured approval definition

**Files:**
- Modify: `apps/erp-server/src/erp_server/settings/base.py`
- Modify: `apps/erp-server/src/modules/integration/feishu/project_incentive_client.py`
- Modify: `apps/erp-server/src/modules/integration/use_cases/project_incentive_configuration.py`
- Modify: `.env.example`

- [ ] Add `PROJECT_INCENTIVE_APPROVAL_CODE` with the formal definition as the default.
- [ ] Replace project incentive definition checks and Feishu request parameters with the configured value.
- [ ] Keep the existing `DEFINITION` export as the formal default for compatibility with existing tests and fixtures.

### Task 3: Verify and integrate

- [ ] Run focused Pytest and Ruff checks.
- [ ] Inspect the diff and commit the change.
- [ ] Merge the commit into the main integration worktree, push the remote branch, update the server runtime configuration, and restart the relevant containers only after verification.
- [ ] Verify the deployed setting and service health without enabling synchronization unless explicitly configured.
