import { expect, test } from "@playwright/test";
import { projectFixture } from "../../../apps/web-admin/src/test/fixtures";

test("master list opens only a verified Feishu project group", async ({ page }) => {
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, user: { id: 1, display_name: "群链接验证", employee_no: "TEST", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "GRANULAR", operations: { "annotation.view_project": true } };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/annotation-projects/projects")) json = { count: 2, items: [
      { ...projectFixture, project_id: 1, project_code: "GROUP-VERIFIED", project_name: "已核验项目", project_group_state: "SUCCEEDED", project_group_chat_id: "oc_synthetic" },
      { ...projectFixture, project_id: 2, project_code: "GROUP-UNKNOWN", project_name: "待核实项目", project_group_state: "UNKNOWN", project_group_chat_id: "oc_unverified" },
    ] };
    else return route.fulfill({ status: 404, json: {} });
    await route.fulfill({ json });
  });
  await page.goto("/projects");
  const verified = page.getByRole("row").filter({ hasText: "GROUP-VERIFIED" });
  const link = verified.getByRole("link", { name: "打开项目群", exact: true });
  await expect(link).toHaveAttribute("href", "https://applink.feishu.cn/client/chat/open?openChatId=oc_synthetic");
  await expect(link).toHaveAttribute("target", "_blank");
  await link.click({ trial: true });
  const unknown = page.getByRole("row").filter({ hasText: "GROUP-UNKNOWN" });
  await expect(unknown.getByRole("link", { name: "打开项目群" })).toHaveCount(0);
  await expect(unknown.getByText("结果待核实", { exact: true })).toBeVisible();
});
