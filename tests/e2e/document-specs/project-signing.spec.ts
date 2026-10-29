import { expect, test } from "@playwright/test";

const initial = { project_id: 12, required: true, state: "PENDING", version: 1, aidp_project_id: "", aidp_subproject_id: "", signing_confirmed_at: null, signing_file_id: null, signing_file_name: "", signing_file_content_type: "", remarks: "", updated_by_name: "", updated_at: null, can_manage: true, can_view_quotation: false, history: [] };
for (const width of [1440, 390]) test(`PMO completes signing from the pool without a quote, then edits with a reason (${width})`, async ({ page }) => {
  await page.setViewportSize({ width, height: 950 });
  let signing: Record<string, unknown> = { ...initial };
  const writes: Record<string, unknown>[] = [];
  await page.route("**/api/v1/**", async route => {
    const request = route.request(); const url = request.url();
    if (url.endsWith("/integrations/files")) {
      expect(request.postData()).toContain("SIGNING");
      return route.fulfill({ json: { file_id: 73, original_name: "signing.pdf", purpose: "SIGNING", size: 3, content_type: "application/pdf" } });
    }
    if (url.includes("/project-signing-todos")) return route.fulfill({ json: { count: writes.length ? 0 : 1, items: writes.length ? [] : [{ id: 7, project_id: 12, project_code: "P12", project_name: "无报价项目", customer_name: "客户甲", pm_name: "项目经理乙", created_at: "2026-10-28T02:00:00Z", status: "OPEN", target_url: "/projects/12/signing" }] } });
    if (url.endsWith("/projects/12/signing")) {
      if (request.method() === "PUT") {
        const body = request.postDataJSON(); writes.push(body);
        const before = { ...signing, history: undefined };
        signing = { ...signing, ...body, state: "CONFIRMED", version: writes.length + 1, signing_file_name: "signing.pdf", signing_file_content_type: "application/pdf", updated_by_name: "PMO甲", updated_at: "2026-10-28T03:00:00Z" };
        signing.history = [{ id: writes.length, version: signing.version, action: writes.length === 1 ? "CONFIRMED" : "UPDATED", actor_name: "PMO甲", recorded_at: "2026-10-28T03:00:00Z", reason: body.reason, source_quote_id: null, before, after: { ...signing, history: undefined } }];
      }
      return route.fulfill({ json: signing });
    }
    return route.fulfill({ json: { count: 0, items: [], can_view: false } });
  });
  await page.goto("/src/test/browser/project-signing.html");
  await page.getByRole("tab", { name: "签单待办", exact: true }).click();
  await page.getByRole("button", { name: "填写签单", exact: true }).click();
  await page.getByRole("button", { name: "填写签单", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "保存签单", exact: true }).click();
  await expect(dialog.getByText("请填写确认时间", { exact: true })).toBeVisible();
  await expect(dialog.getByText("请上传签单凭证", { exact: true })).toBeVisible();
  expect(writes).toHaveLength(0);
  const at = dialog.getByLabel("确认时间（北京时间）", { exact: true });
  await at.fill("2026-10-28 10:30"); await at.press("Enter"); await at.press("Tab");
  await dialog.getByLabel("上传受控文件").setInputFiles({ name: "signing.pdf", mimeType: "application/pdf", buffer: Buffer.from("pdf") });
  await expect(dialog.getByRole("link", { name: "signing.pdf" })).toBeVisible();
  await dialog.getByRole("button", { name: "保存签单", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("已签单", { exact: true })).toBeVisible();
  await expect(page.getByText("项目资料刷新 1 次")).toBeVisible();
  expect(writes[0]).toMatchObject({ version: 1, signing_file_id: 73, signing_confirmed_at: "2026-10-28T10:30:00+08:00", aidp_project_id: "", aidp_subproject_id: "" });
  await page.getByRole("button", { name: "修改签单", exact: true }).click();
  await dialog.getByRole("button", { name: "保存签单", exact: true }).click();
  await expect(dialog.getByText("请填写修改原因", { exact: true })).toBeVisible();
  expect(writes).toHaveLength(1);
  await dialog.getByLabel("修改原因", { exact: true }).fill("客户编号更正");
  await dialog.getByLabel("AIDP项目ID", { exact: true }).fill("AIDP-12");
  await dialog.getByRole("button", { name: "保存签单", exact: true }).click();
  await expect(page.getByRole("region", { name: "签单修改记录" })).toContainText("客户编号更正");
  expect(writes[1]).toMatchObject({ version: 2, aidp_project_id: "AIDP-12", reason: "客户编号更正" });
  await page.getByRole("button", { name: "返回待办", exact: true }).click();
  await page.getByRole("tab", { name: "签单待办", exact: true }).click();
  await expect(page.getByText("暂无签单待办")).toBeVisible();
});

test("PM reads signing independently and never gets the signing task tab", async ({ page }) => {
  await page.route("**/api/v1/**", route => route.fulfill({ json: route.request().url().endsWith("/signing") ? { ...initial, can_manage: false, aidp_project_id: "客户项目123" } : { count: 0, items: [], can_view: false } }));
  await page.goto("/src/test/browser/project-signing.html?role=pm");
  await expect(page.getByText("客户项目123", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /填写签单|修改签单/ })).toHaveCount(0);
  await page.getByRole("button", { name: "返回待办" }).click();
  await expect(page.getByRole("tab", { name: "待我处理" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "签单待办" })).toHaveCount(0);
});
