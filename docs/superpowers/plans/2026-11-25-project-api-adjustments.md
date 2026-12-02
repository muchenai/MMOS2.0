# Project API Adjustments Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the two approved Feishu API changes, preserve legacy query compatibility, and verify the new behavior through backend and frontend regression tests.

**Architecture:** Project metrics will resolve output date bounds and attendance month independently in the use case, then pass the same output bounds to summary, issue, and detail queries. Project list filters will normalize legacy scalar values and repeated array values into field-specific `__in` filters while retaining existing authorization, finance, search, date, sorting, and pagination logic.

**Tech Stack:** Django 5.2, Django Ninja, PostgreSQL ORM, React 19, TypeScript, Ant Design, Vitest.

**Spec:** The two Feishu documents supplied by the user, revisions 2.

## Global Constraints

- `date_from` and `date_to` are an inclusive pair. Supplying only one returns HTTP 422.
- `attendance_month` controls attendance only. `date_from` and `date_to` control output only.
- Legacy `month`, `status`, `customer_id`, `pm_id`, `risk_level`, `confidentiality_level`, `invoice_status`, and `receipt_status` remain supported.
- Repeated array filters are unions within a field and intersections across fields.
- OpenAPI and generated API client files must be regenerated after route changes.

### Task 1: Metrics date-range contract

Modify `project_metrics.py` and `output_api.py`. Add failing tests in `test_project_metrics.py` for independent attendance month, inclusive output date range, all-history output when no range is supplied, and matching date bounds on both issue endpoints.

### Task 2: Project list repeated filters

Modify `api.py` and `use_cases/projects.py`. Add backend tests for repeated status/customer/PM/risk/security/invoice/receipt values, scalar compatibility, and empty results.

### Task 3: Frontend query and filter controls

Modify `ProjectMetrics.tsx`, issue detail components, `ProjectList.tsx`, `ProjectFilterSelect.tsx`, and `api.ts`. Add Vitest coverage for date-range query serialization, attendance month serialization, issue query propagation, and multi-select retention.

### Task 4: Contract generation and verification

Run `pnpm api-client:generate`, targeted pytest and Vitest suites, Ruff, Django checks, migration drift checks, ESLint, TypeScript, `git diff --check`, then commit the complete change.

### 试标列表多选筛选（2026-11-30）

各接口的现状、后端建议和验收条件见[项目管理前端接口调整说明](../../project-workspace-api-adjustments.md)。

`GET /api/v1/annotation-projects/trials` 目前接受单值 `customer_id`、`pm_id` 和 `project_status`。管理端通过现有接口取得各选项的全部匹配记录，以试标 ID 合并同字段结果、求不同字段的交集，按试标 ID 降序分页。现有试标状态、搜索词、日期和可见范围继续生效。

如后端增加原生多选，建议新增可重复传入的 `customer_ids`、`pm_ids`（正整数）和 `project_statuses`（项目状态枚举），兼容原有单值参数。建议先完成可见范围和筛选，再计算 `count` 和执行分页。示例为 `?customer_ids=2&customer_ids=4&pm_ids=7&pm_ids=8`。此扩展尚未实施，现有前端可独立使用。
