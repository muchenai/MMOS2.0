import { expect, test } from "@playwright/test";

for (const width of [1280, 390]) test(`document editor keeps drafts and supports retry at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  let management = "https://example.com/management", output = "", version = 0, fail = false;
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (path.endsWith("/startup/links") && method === "POST") management = route.request().postDataJSON().url;
    if (path.endsWith("/startup") || path.endsWith("/startup/links")) return route.fulfill({ json: {
      project_id: 7, project_version: 4, flow_revision: 7, project_status: "WAITING_START", links: {},
      management_document_url: management, latest_attendance_url: "https://example.com/attendance",
      missing_conditions: ["OUTPUT"], progression_status: "COMPLETE", can_submit: true, can_submit_management: true,
    } });
    if (path.endsWith("/output-config")) {
      if (method === "PUT") {
        if (fail) return route.fulfill({ status: 422, json: { detail: "来源校验失败" } });
        output = route.request().postDataJSON().table_url; version++;
      }
      return route.fulfill({ json: { project_id: 7, version, kind: "FEISHU", table_url: output, status: output ? "CONFIGURED" : "UNCONFIGURED", can_edit: true, field_mapping: {}, present_columns: [], missing_columns: [], sync_ready: !!output } });
    }
    return route.fulfill({ status: 404, json: { detail: "Unexpected test request" } });
  });
  await page.goto("/src/test/browser/documents.html");
  await expect(page.getByRole("link", { name: "打开管理文档" })).toBeVisible();
  await expect(page.getByText("启动资料", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "维护文档" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  expect((await dialog.boundingBox())!.width).toBeLessThanOrEqual(width);
  const source = page.getByLabel("飞书产出表格链接");
  const url = "https://tenant.feishu.cn/sheets/doc?sheet=one";
  await source.fill(url);
  await page.getByLabel("项目管理文档链接").fill("https://example.com/changed");
  await page.getByRole("button", { name: "保存管理文档", exact: true }).click();
  await expect(page.getByText("管理文档已保存")).toBeVisible();
  await expect(source).toHaveValue(url);
  fail = true;
  await page.getByRole("button", { name: /保存产出配置/ }).click();
  await expect(page.getByText("来源校验失败")).toBeVisible();
  await expect(source).toHaveValue(url);
  fail = false;
  await page.getByRole("button", { name: /保存产出配置/ }).click();
  await expect(page.getByText("产出来源配置已保存")).toBeVisible();
  await page.getByRole("button", { name: "关闭", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "维护文档" }).click();
  await expect(source).toHaveValue(url);
  await expect(page.getByLabel("项目管理文档链接")).toHaveValue("https://example.com/changed");
});
