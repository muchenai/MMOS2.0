import { expect, test, type Page } from "@playwright/test";

async function documentsPage(page: Page, width: number, managementSubmitted = true) {
  await page.setViewportSize({ width, height: 900 });
  const state = { management: "https://example.com/management", output: "", version: 0, fail: false, managementSubmitted };
  const commands: Record<string, unknown>[] = [];
  const detail = () => ({
    project_id: 7, project_version: 4, flow_revision: 7, project_status: managementSubmitted ? "OPERATING" : "WAITING_START", links: {},
    management_document_url: state.management, latest_attendance_url: "https://example.com/attendance",
    missing_conditions: [...(state.managementSubmitted ? [] : ["MANAGEMENT"]), ...(state.output ? [] : ["OUTPUT"])],
    progression_status: "COMPLETE", can_submit: true, can_submit_management: true, can_manage_output: true, can_view_output: true,
  });
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/startup/documents") && route.request().method() === "POST") {
      const body = route.request().postDataJSON();
      commands.push(body);
      if (state.fail) return route.fulfill({ status: 422, json: { detail: "来源校验失败" } });
      if (body.management_url !== undefined) { state.management = body.management_url; state.managementSubmitted = true; }
      if (body.output !== undefined) { state.output = body.output.table_url; state.version++; }
      return route.fulfill({ json: detail() });
    }
    if (path.endsWith("/startup")) return route.fulfill({ json: detail() });
    if (path.endsWith("/output-config")) return route.fulfill({ json: {
      project_id: 7, version: state.version, kind: "FEISHU", table_url: state.output, file_id: null, file_name: "", sheet_name: "",
      status: state.output ? "CONFIGURED" : "UNCONFIGURED", can_edit: true, field_mapping: {}, present_columns: [], missing_columns: [],
      validated_at: null, schema_status: "NOT_READ", schema_error_code: "", collection_status: "NOT_CONNECTED", sync_ready: !!state.output,
      document_id: "", table_id: "", view_id: "", resource_kind: "SHEETS", logical_source_id: "",
    } });
    return route.fulfill({ status: 404, json: { detail: "Unexpected test request" } });
  });
  await page.goto("/src/test/browser/documents.html");
  await expect(page.getByRole("link", { name: "打开管理文档" })).toBeVisible();
  await page.getByRole("button", { name: "维护文档" }).click();
  const dialog = page.getByRole("dialog", { name: "维护文档" });
  await expect(dialog).toBeVisible();
  expect((await dialog.boundingBox())!.width).toBeLessThanOrEqual(width);
  if (managementSubmitted) await expect(page.getByLabel("飞书产出表格链接")).toBeVisible();
  else await expect(page.getByLabel("飞书产出表格链接")).toHaveCount(0);
  return { state, commands, dialog };
}

for (const width of [1280, 390]) {
  test(`document editor keeps both drafts and retries the unified save at ${width}px`, async ({ page }) => {
    const { state, commands, dialog } = await documentsPage(page, width);
    const source = page.getByLabel("飞书产出表格链接");
    const management = page.getByLabel("项目管理文档链接");
    const url = "https://tenant.feishu.cn/sheets/doc?sheet=one";
    await source.fill(url);
    await management.fill("https://example.com/changed");
    state.fail = true;
    await page.getByRole("button", { name: /保存资料$/ }).click();
    await expect(page.getByText("来源校验失败")).toBeVisible();
    await expect(source).toHaveValue(url);
    await expect(management).toHaveValue("https://example.com/changed");
    expect(commands).toHaveLength(1);
    expect(commands[0]).toEqual({ version: 4, idempotency_key: expect.any(String), management_url: "https://example.com/changed", output: { version: 0, kind: "FEISHU", table_url: url, file_id: null, sheet_name: "", mapping_confirmed: false } });
    state.fail = false;
    await page.getByRole("button", { name: /保存资料$/ }).click();
    await expect(dialog).toHaveCount(0);
    expect(commands).toHaveLength(2);
    expect(commands[1]).toEqual(commands[0]);
    await page.getByRole("button", { name: "维护文档" }).click();
    await expect(source).toHaveValue(url);
    await expect(management).toHaveValue("https://example.com/changed");
  });

  test(`inherited management link can be explicitly confirmed without edits at ${width}px`, async ({ page }) => {
    const { commands, dialog } = await documentsPage(page, width, false);
    const management = page.getByLabel("项目管理文档链接");
    const confirmation = page.getByRole("checkbox", { name: "确认使用此链接作为本轮启动管理文档" });
    const save = page.getByRole("button", { name: /保存资料$/ });
    await expect(management).toHaveValue("https://example.com/management");
    await expect(confirmation).not.toBeChecked();
    await expect(save).toBeDisabled();
    expect(commands).toHaveLength(0);
    await confirmation.check();
    await expect(save).toBeEnabled();
    await expect(page.getByText("管理文档已确认，保存后提交")).toBeVisible();
    await save.click();
    await expect(dialog).toHaveCount(0);
    expect(commands).toEqual([{ version: 4, idempotency_key: expect.any(String), management_url: "https://example.com/management" }]);
    await page.getByRole("button", { name: "维护文档" }).click();
    await expect(management).toHaveValue("https://example.com/management");
    await expect(confirmation).toHaveCount(0);
    await expect(save).toBeDisabled();
    await page.getByRole("button", { name: "取消", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    expect(commands).toHaveLength(1);
  });
}
