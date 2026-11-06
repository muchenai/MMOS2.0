import { expect, test, type Page } from "@playwright/test";
import type { components } from "../../../packages/api-client/src/generated/schema";

type Status = components["schemas"]["SystemRuntimeStatus"];

function statusFixture(): Status {
  const observed = "2026-11-06T07:00:00Z";
  const revision = "ffffffffffffffffffffffffffffffffffffffff";
  return {
    checked_at: observed,
    backend_revision: revision,
    config_version: "test-project-config-1",
    consistency: "mismatch",
    consistency_reasons: ["revision_mismatch"],
    components: [
      { key: "web", label: "后端", state: "ready", revision, config_version: "test-project-config-1", observed_at: observed, reason_code: null },
      { key: "database", label: "数据库", state: "ready", revision: null, config_version: null, observed_at: observed, reason_code: null },
      { key: "cache", label: "缓存", state: "ready", revision: null, config_version: null, observed_at: observed, reason_code: null },
      { key: "project_worker", label: "项目任务", state: "ready", revision: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", config_version: "test-project-config-1", observed_at: observed, reason_code: null },
      { key: "project_beat", label: "项目调度", state: "unknown", revision: null, config_version: null, observed_at: null, reason_code: "heartbeat_malformed" },
      { key: "hr_tasks", label: "人事任务", state: "not_integrated", revision: null, config_version: null, observed_at: null, reason_code: "signal_not_integrated" },
      { key: "finance_tasks", label: "财务任务", state: "not_integrated", revision: null, config_version: null, observed_at: null, reason_code: "signal_not_integrated" },
    ],
    jobs: [
      { key: "output", label: "产出同步", state: "ready", observed_at: observed, queued: 2, running: 1, failed: 3, last_success_at: observed, last_failure_at: "2026-11-06T06:00:00Z", issues: [{ code: "queue_backlog", count: 1 }] },
      { key: "attendance", label: "出勤读取", state: "unknown", observed_at: null, queued: null, running: null, failed: null, last_success_at: null, last_failure_at: null, issues: [{ code: "task_observation_unavailable", count: 1 }] },
    ],
  };
}

async function mockRuntime(page: Page, allowed = true) {
  const control = { responseStatus: 200, runtimeReads: 0, writes: [] as string[] };
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() !== "GET") {
      control.writes.push(path);
      await route.fulfill({ status: 405, json: { detail: "Read only fixture" } });
      return;
    }
    if (path.endsWith("/iam/session")) {
      await route.fulfill({ json: { authenticated: true, configured: true, sso_enabled: true, user: { id: 71, display_name: "状态查看测试", employee_no: "SYNTHETIC71", permissions: [] } } });
    } else if (path.endsWith("/capabilities")) {
      await route.fulfill({ json: { permissions_mode: "GRANULAR", operations: { "iam.view_system_status": allowed }, can_view_projects: false, can_edit_projects: false, manage_all_projects: false, can_direct_create_project: false, manage_customers: false, manage_people: false, manage_person_links: false, person_id: 71 } });
    } else if (path.endsWith("/runtime-status")) {
      control.runtimeReads += 1;
      await route.fulfill({ status: control.responseStatus, json: control.responseStatus === 200 ? statusFixture() : { detail: "无权访问" } });
    } else {
      await route.fulfill({ json: { count: 0, unread_count: 0, items: [] } });
    }
  });
  return control;
}

test("runtime status is read only, shows mismatches and unknown signals, and fits narrow screens", async ({ page }, testInfo) => {
  const control = await mockRuntime(page);
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.goto("/system-status");
  await expect(page.getByRole("heading", { name: "运行状态", exact: true })).toBeVisible();
  await expect(page.getByText(/不一致/).first()).toBeVisible();
  await expect(page.getByText("未接入", { exact: true })).toHaveCount(2);
  await expect(page.getByText("未知", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /重启|清缓存|重试任务/ })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("system-status-desktop.png"), fullPage: true, animations: "disabled" });
  const before = control.runtimeReads;
  await page.getByRole("button", { name: /刷新/ }).click();
  await expect.poll(() => control.runtimeReads).toBeGreaterThan(before);
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(page.getByRole("heading", { name: "运行状态", exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "组件状态表" }).getByText("就绪", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("未接入", { exact: true }).first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.screenshot({ path: testInfo.outputPath("system-status-mobile.png"), fullPage: true, animations: "disabled" });
  expect(control.writes).toEqual([]);
});

test("direct navigation without the dedicated capability does not request runtime facts", async ({ page }) => {
  const control = await mockRuntime(page, false);
  await page.goto("/system-status");
  await expect(page.getByText("对象不存在或当前账号无权访问")).toBeVisible();
  await expect(page.getByRole("heading", { name: "运行状态", exact: true })).toHaveCount(0);
  expect(control.runtimeReads).toBe(0);
  expect(control.writes).toEqual([]);
});

test("a denied refresh removes previously visible runtime facts", async ({ page }) => {
  const control = await mockRuntime(page);
  await page.goto("/system-status");
  await expect(page.getByText(/ffffffff/).first()).toBeVisible();
  control.responseStatus = 403;
  await page.getByRole("button", { name: /刷新/ }).click();
  await expect(page.getByText("对象不存在或当前账号无权访问")).toBeVisible();
  await expect(page.getByText(/ffffffff/)).toHaveCount(0);
  expect(control.writes).toEqual([]);
});
