import { expect, test } from "@playwright/test";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";

test("revision7 pause requires a reason and delivery remains separate from final acceptance", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(crypto, "randomUUID", { value: undefined, configurable: true }));
  let project = { ...projectFixture, flow_revision: 7, commercial_workflow_version: 2, status: "OPERATING", lifecycle_actions: ["PAUSE", "STAGE_DELIVER", "FINAL_DELIVER", "CONFIRM_OPERATING"], can_view_history: true };
  const commands: Record<string, unknown>[] = [];
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/delivery-action")) {
      const body = route.request().postDataJSON(); commands.push(body);
      const status = body.action === "PAUSE" ? "PAUSED" : body.action === "RESUME" ? "OPERATING" : "FINAL_DELIVERED";
      project = { ...project, status, version: project.version + 1, lifecycle_actions: status === "PAUSED" ? ["RESUME"] : status === "OPERATING" ? ["PAUSE", "FINAL_DELIVER"] : [] };
      json = { project_id: 1, project_status: status, project_version: project.version, lifecycle_actions: project.lifecycle_actions };
    } else if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, user: { id: 1, display_name: "测试PM", employee_no: "E001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { ...legacyCapabilities, flow_revision: 7, can_view_projects: true, person_id: 1 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/projects/1")) json = project;
    else if (path.endsWith("/startup")) json = { project_id: 1, flow_revision: 7, project_status: project.status, project_version: project.version, links: {}, missing_conditions: [], progression_status: "COMPLETE", can_submit: false };
    else if (path.endsWith("/projects/1/history")) json = { application: { actor_id: 1, created_at: project.created_at, snapshot: {}, reviews: [] }, statuses: [], operations: [] };
    else if (path.endsWith("/maintenance")) json = { items: [] };
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.goto("/projects/1");
  await expect(page.getByRole("button", { name: "阶段交付", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "更多操作" }).click();
  await page.getByRole("menuitem", { name: "项目暂停" }).click();
  await expect(page.getByLabel("暂停原因")).toBeVisible();
  await page.getByLabel("暂停原因").fill("   ");
  await page.getByRole("button", { name: "确 定" }).click();
  await expect(page.getByText("请填写暂停原因")).toBeVisible();
  expect(commands).toHaveLength(0);
  await page.getByLabel("暂停原因").fill("客户调整交付计划");
  await page.getByRole("button", { name: "确 定" }).click();
  await expect.poll(() => project.status).toBe("PAUSED");
  expect(commands[0]).toMatchObject({ action: "PAUSE", reason: "客户调整交付计划", idempotency_key: expect.any(String) });
  await page.getByRole("button", { name: "更多操作" }).click();
  await page.getByRole("menuitem", { name: "项目恢复" }).click();
  await expect(page.getByRole("button", { name: "最终交付", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "最终交付", exact: true }).click();
  await expect.poll(() => project.status).toBe("FINAL_DELIVERED");
  expect(project.status).not.toBe("CLOSED");
  expect(commands.map(command => command.action)).toEqual(["PAUSE", "RESUME", "FINAL_DELIVER"]);
});
