import { expect, test } from "@playwright/test";

for (const width of [1440, 390]) test(`document feedback preserves partial failure and retry without duplicate toasts (${width}px)`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  let management = "https://example.com/manage";
  let failed = false;
  let writes = 0;
  const detail = () => ({
    project_id: 7, project_version: 4, flow_revision: 7, project_status: "WAITING_START", links: {},
    management_document_url: management, missing_conditions: ["OUTPUT"], can_submit_management: true,
    can_view_output: false, can_retry: failed, progression_status: failed ? "FAILED" : "COMPLETE",
  });
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/startup/documents") && route.request().method() === "POST") {
      management = route.request().postDataJSON().management_url;
      writes++; failed = true;
      return route.fulfill({ json: detail() });
    }
    if (path.endsWith("/startup/retry") && route.request().method() === "POST") {
      failed = false;
      return route.fulfill({ json: detail() });
    }
    if (path.endsWith("/startup")) return route.fulfill({ json: detail() });
    return route.fulfill({ status: 404, json: { detail: "Unexpected test request" } });
  });
  await page.goto("/src/test/browser/documents.html");
  await page.getByRole("button", { name: "维护文档", exact: true }).click();
  await page.getByLabel("项目管理文档链接").fill("https://example.com/new");
  await page.getByRole("button", { name: "保存资料" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("资料已保存，流程更新未完成", { exact: true })).toBeVisible();
  await expect(page.locator(".ant-message-notice")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "打开管理文档" })).toHaveAttribute("href", management);
  await page.getByRole("button", { name: "重试更新" }).click();
  await expect(page.getByText("资料已保存，流程更新未完成", { exact: true })).toHaveCount(0);
  expect(writes).toBe(1);
  await expect(page.getByText("待完成：产出表", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
