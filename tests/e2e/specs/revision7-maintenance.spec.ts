import { expect, test, type Page } from "@playwright/test";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";

async function clickMoreAction(page: Page, name: string) {
  await page.mouse.move(0, 0);
  const trigger = page.getByRole("button", { name: "更多操作" });
  await expect(trigger).toBeVisible();
  await trigger.click();
  const item = page.getByRole("menuitem", { name });
  await expect(item).toBeVisible();
  const triggerBox = (await trigger.boundingBox())!;
  const top = triggerBox.y + triggerBox.height;
  // Wait until AntD's slide-up appear transition completes before clicking; clicking
  // mid-transform triggers Chromium's scrollIntoViewIfNeeded on the body-end portal
  // wrapper, shifting the absolute dropdown momentarily under the topbar user avatar.
  await expect.poll(async () => {
    const settled = await item.evaluate((el) => {
      const dropdown = el.closest(".ant-dropdown");
      if (!dropdown) return false;
      return getComputedStyle(dropdown).transform === "none" && !dropdown.className.includes("ant-slide-up");
    });
    if (!settled) return false;
    const box = await item.boundingBox();
    return box !== null && box.y >= top - 2 && box.y <= top + 80;
  }).toBe(true);
  await item.click();
}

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
    else if (path.endsWith("/notifications/unread-count")) json = { unread_count: 0 };
    else if (path.endsWith("/project-groups/projects/1")) json = { state: null, chat_id: "", excluded_member_count: 0, group_name: "", member_count: 0, reason: "", request_id: null, verified_member_count: 0 };
    else if (path.endsWith("/projects/1/children")) json = { count: 0, items: [] };
    else if (path.endsWith("/projects/1")) json = project;
    else if (path.endsWith("/startup")) json = { project_id: 1, flow_revision: 7, project_status: project.status, project_version: project.version, links: {}, missing_conditions: [], progression_status: "COMPLETE", can_submit: false };
    else if (path.endsWith("/projects/1/history")) json = { application: { actor_id: 1, created_at: project.created_at, snapshot: {}, reviews: [] }, statuses: [], operations: [] };
    else if (path.endsWith("/maintenance")) json = { items: [] };
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.goto("/projects/1");
  await expect(page.getByRole("heading", { name: projectFixture.project_name, exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "更多操作" })).toBeVisible();
  await expect(page.getByRole("button", { name: "阶段交付", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "最终交付", exact: true })).toHaveCount(0);
  await clickMoreAction(page, "项目暂停");
  const confirmPause = page.getByRole("dialog", { name: "项目暂停" }).getByRole("button", { name: "确定", exact: true });
  await expect(page.getByLabel("暂停原因")).toBeVisible();
  await page.getByLabel("暂停原因").fill("   ");
  await confirmPause.click();
  await expect(page.getByText("请填写暂停原因")).toBeVisible();
  expect(commands).toHaveLength(0);
  await page.getByLabel("暂停原因").fill("客户调整交付计划");
  await confirmPause.click();
  await expect.poll(() => project.status).toBe("PAUSED");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("已暂停", { exact: true })).toBeVisible();
  expect(commands[0]).toMatchObject({ action: "PAUSE", reason: "客户调整交付计划", idempotency_key: expect.any(String) });
  await clickMoreAction(page, "项目恢复");
  await expect.poll(() => project.status).toBe("OPERATING");
  await expect(page.getByRole("button", { name: "最终交付", exact: true })).toHaveCount(0);
  expect(project.status).not.toBe("CLOSED");
  expect(commands.map(command => command.action)).toEqual(["PAUSE", "RESUME"]);
});
