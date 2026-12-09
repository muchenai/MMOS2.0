import { expect, test } from "@playwright/test";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";

for (const width of [1440, 390]) {
  test(`PM opens missing startup material from personal inbox (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    let outputSaved = false;
    let managementSaved = false;
    let outputWrites = 0;
    let managementWrites = 0;
    let failedManagementCommand: unknown;
    let projectReads = 0;
    await page.route("**/api/v1/**", async route => {
      const path = new URL(route.request().url()).pathname;
      const method = route.request().method();
      if (method === "PUT") {
        if (!path.endsWith("/output-config")) return route.fulfill({ status: 405, json: {} });
        const body = route.request().postDataJSON();
        expect(body.table_url).toBe("https://tenant.feishu.cn/sheets/book?sheet=quality");
        expect(body.field_mapping).toEqual({ 产出量: "实际产量" });
        expect(body.mapping_confirmed).toBe(true);
        expect(body.version).toBe(0);
        outputWrites++;
        if (outputWrites === 1) {
          return route.fulfill({ status: 422, json: { detail: "来源暂时无法读取，资料尚未保存" } });
        }
        outputSaved = true;
        return route.fulfill({ json: { project_id: 7, version: 1, table_url: body.table_url, kind: "FEISHU", status: "CONFIGURED", can_edit: true, present_columns: ["日期", "工号"], missing_columns: [], field_mapping: body.field_mapping, validated_at: "2026-10-26T10:00:00Z" } });
      }
      if (method === "POST") {
        if (path.endsWith("/output-config/preview")) return route.fulfill({ json: {
          actual_columns: ["日期", "工号", "项目名称", "实际产量", "备注"], canonical_columns: ["日期", "工号", "项目名称", "产出量", "有效产出量"], mapped_columns: ["日期", "工号", "项目名称"], missing_columns: ["产出量", "有效产出量"], field_mapping: {}, suggested_mapping: { 产出量: "实际产量" },
        } });
        if (path.endsWith("/startup/documents")) {
          const body = route.request().postDataJSON();
          expect(body.management_url).toBe("https://example.com/manage");
          expect(body.version).toBe(4);
          managementWrites++;
          if (managementWrites === 1) {
            failedManagementCommand = body;
            return route.fulfill({ status: 422, json: { detail: "管理文档暂时无法保存，请重试" } });
          }
          expect(body).toEqual(failedManagementCommand);
          managementSaved = true;
          return route.fulfill({ json: { project_id: 7, project_version: 5, flow_revision: 7, project_status: "WAITING_START", links: outputSaved ? { OUTPUT: { url: "https://tenant.feishu.cn/sheets/book?sheet=quality", submitted_at: "2026-10-26T10:00:00Z", submitted_by_id: 1, validated: true } } : {}, missing_conditions: ["QUOTATION"], management_document_url: body.management_url, progression_status: "COMPLETE", can_submit_management: true, can_manage_output: true, can_view_output: true } });
        }
        if (!path.endsWith("/output-config/source-options")) return route.fulfill({ status: 405, json: {} });
        return route.fulfill({ json: { options: [
          { label: "标注产出", canonical_url: "https://tenant.feishu.cn/sheets/book?sheet=output", resource_kind: "SHEETS", document_id: "book", table_id: "output", view_id: "" },
          { label: "质检产出", canonical_url: "https://tenant.feishu.cn/sheets/book?sheet=quality", resource_kind: "SHEETS", document_id: "book", table_id: "quality", view_id: "" },
        ] } });
      }
      if (path.endsWith("/projects/7")) projectReads++;
      const missing_conditions = [
        ...(managementSaved ? [] : ["MANAGEMENT"]),
        ...(outputSaved ? [] : ["OUTPUT"]),
      ];
      const detail = {
        project_id: 7, project_version: managementSaved ? 5 : 4, flow_revision: 7,
        project_status: "WAITING_START", first_started_at: null,
        management_document_url: managementSaved ? "https://example.com/manage" : "",
        links: outputSaved ? { OUTPUT: { url: "https://tenant.feishu.cn/sheets/book?sheet=quality", submitted_at: "2026-10-26T10:00:00Z", submitted_by_id: 1, validated: true } } : {},
        missing_conditions,
        progression_status: "COMPLETE", can_submit: true, can_submit_management: true, can_manage_output: true, can_view_output: true,
      };
      const json = path.endsWith("/iam/session")
        ? { authenticated: true, configured: true, user: { id: 1, display_name: "测试PM", employee_no: "TEST001", permissions: [] } }
        : path.endsWith("/capabilities") ? { ...legacyCapabilities, can_view_projects: true, can_edit_projects: true }
        : path.endsWith("/todos/count") ? { count: managementSaved ? 1 : 2 }
        : path.endsWith("/project-work-items") ? { count: 1, items: [{
          id: 3, project_id: 7, project_code: "C007", project_name: "启动测试",
          kind: "STARTUP_OUTPUT", title: "配置产出表", status: "OPEN",
          created_at: "2026-10-26T10:00:00Z", completed_at: null, target_url: "/projects/7/startup/OUTPUT",
        }] }
        : /\/startup(?:\/links)?$/.test(path) ? detail
        : path.endsWith("/output-config") ? { project_id: 7, version: outputSaved ? 1 : 0, table_url: outputSaved ? "https://tenant.feishu.cn/sheets/book?sheet=quality" : "", kind: "FEISHU", status: outputSaved ? "CONFIGURED" : "UNCONFIGURED", can_edit: true, present_columns: ["日期", "工号"], missing_columns: [], field_mapping: {}, validated_at: outputSaved ? "2026-10-26T10:00:00Z" : null }
        : path.endsWith("/projects/7") ? { ...projectFixture, project_id: 7, project_name: "启动测试", flow_revision: 7, status: "WAITING_START" }
        : { count: 0, items: [] };
      await route.fulfill({ json });
    });
    await page.goto("/todos");
    await expect(page.getByRole("button", { name: "待办，2 项待处理" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.getByRole("tab", { name: "项目事项", exact: true }).click();
    await page.getByRole("tab", { name: "项目资料待办", exact: true }).click();
    await page.getByRole("button", { name: "去填写", exact: true }).click();
    await expect(page).toHaveURL(/\/projects\/7\/startup\/OUTPUT$/);
    await expect(page.getByRole("tab", { name: "文档与附件", exact: true })).toHaveAttribute("aria-selected", "true");
    const outputDialog = page.getByRole("dialog", { name: "产出来源配置" });
    await expect(outputDialog).toBeVisible();
    const input = outputDialog.getByLabel("飞书产出表格链接", { exact: true });
    await expect(input).toBeFocused();
    await input.fill("https://tenant.feishu.cn/sheets/book");
    await outputDialog.getByRole("button", { name: "读取子表或视图", exact: true }).click();
    await outputDialog.getByLabel("选择子表或视图", { exact: true }).click();
    await page.locator(".ant-select-item-option-content").getByText("质检产出", { exact: true }).click();
    await expect(outputDialog.getByTitle("质检产出")).toBeVisible();
    await outputDialog.getByRole("button", { name: "下一步：预览字段" }).click();
    const table = outputDialog.getByRole("table", { name: "字段预览与映射" });
    await expect(table.getByRole("columnheader", { name: "系统字段" })).toBeVisible();
    await expect(table.getByRole("rowheader", { name: "日期" })).toHaveCount(0);
    await outputDialog.getByRole("button", { name: "采用建议映射", exact: true }).click();
    await outputDialog.getByRole("button", { name: "下一步：确认配置", exact: true }).click();
    await expect(outputDialog.getByText("手动表头映射清单（共 1 项）")).toBeVisible();
    await outputDialog.getByLabel("确认使用以上字段映射", { exact: true }).check();
    await expect(page.getByRole("dialog")).toHaveCount(1);
    expect(await outputDialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    await outputDialog.getByRole("button", { name: "保存产出配置" }).click();
    await expect(outputDialog.getByText("来源暂时无法读取，资料尚未保存", { exact: true })).toBeVisible();
    expect(projectReads).toBe(1);
    await outputDialog.getByRole("button", { name: "保存产出配置" }).click();
    await expect(outputDialog).toHaveCount(0);
    expect(outputWrites).toBe(2);
    await expect.poll(() => projectReads).toBe(2);

    await page.getByRole("button", { name: "维护文档", exact: true }).click();
    const docDialog = page.getByRole("dialog", { name: "维护文档" });
    await expect(docDialog).toBeVisible();
    await docDialog.getByLabel("项目管理文档链接", { exact: true }).fill("https://example.com/manage");
    await expect.poll(() => docDialog.evaluate(el => getComputedStyle(el.closest(".ant-modal") ?? el).transform)).toBe("none");
    const footer = docDialog.locator(".project-documents-footer");
    const before = await footer.boundingBox();
    expect(before!.y + before!.height).toBeLessThanOrEqual(900);
    await docDialog.locator(".project-documents-body").evaluate(element => { element.scrollTop = element.scrollHeight; });
    expect(await footer.boundingBox()).toEqual(before);
    expect(await docDialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    await docDialog.getByRole("button", { name: "保存资料" }).click();
    await expect(docDialog.getByText("管理文档暂时无法保存，请重试", { exact: true })).toBeVisible();
    await expect(docDialog.getByLabel("项目管理文档链接", { exact: true })).toHaveValue("https://example.com/manage");
    expect(projectReads).toBe(2);
    await docDialog.getByRole("button", { name: "保存资料" }).click();
    await expect(page.getByRole("button", { name: "待办，1 项待处理" })).toBeVisible();
    await expect(docDialog).toHaveCount(0);
    await expect(page.getByRole("link", { name: "打开管理文档" })).toBeVisible();
    expect(managementWrites).toBe(2);
    await expect.poll(() => projectReads).toBe(3);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}

test("unified documents uploads a real file before submitting the output draft", async ({ page }) => {
  let releaseUpload!: () => void;
  const uploadReady = new Promise<void>(resolve => { releaseUpload = resolve; });
  let uploads = 0;
  let writes = 0;
  const detail = { project_id: 7, project_version: 4, flow_revision: 7, project_status: "WAITING_START", links: {}, missing_conditions: ["OUTPUT", "QUOTATION"], management_document_url: "https://example.com/existing", progression_status: "COMPLETE", can_submit_management: false, can_manage_output: true, can_view_output: true, can_retry: false };
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (method === "POST") {
      expect(path.endsWith("/integrations/files")).toBe(true);
      uploads++;
      expect(route.request().headers()["content-type"]).toContain("multipart/form-data");
      expect(route.request().postDataBuffer()?.toString()).toContain('filename="output.csv"');
      await uploadReady;
      return route.fulfill({ json: { file_id: 19, original_name: "output.csv" } });
    }
    if (method === "PUT") {
      expect(path.endsWith("/output-config")).toBe(true);
      expect(route.request().postDataJSON()).toEqual({ version: 0, kind: "FILE", table_url: "", file_id: 19, sheet_name: "", mapping_confirmed: false });
      writes++;
      return route.fulfill({ json: { project_id: 7, version: 1, kind: "FILE", file_id: 19, file_name: "output.csv", sheet_name: "", status: "CONFIGURED", can_edit: true, field_mapping: {}, present_columns: [], missing_columns: [], schema_status: "NOT_READ", schema_error_code: "" } });
    }
    const json = path.endsWith("/iam/session") ? { authenticated: true, configured: true, user: { id: 1, display_name: "测试PM", employee_no: "TEST001", permissions: [] } }
      : path.endsWith("/capabilities") ? { ...legacyCapabilities, can_view_projects: true, can_edit_projects: true }
      : path.endsWith("/startup") ? detail
      : path.endsWith("/output-config") ? { project_id: 7, version: 0, kind: "FILE", file_id: null, file_name: "", sheet_name: "", status: "UNCONFIGURED", can_edit: true, field_mapping: {}, present_columns: [], missing_columns: [], schema_status: "NOT_READ", schema_error_code: "" }
      : path.endsWith("/projects/7") ? { ...projectFixture, project_id: 7, flow_revision: 7, status: "WAITING_START" }
      : { count: 0, items: [] };
    return route.fulfill({ json });
  });
  await page.goto("/projects/7/startup/OUTPUT");
  const dialog = page.getByRole("dialog", { name: "产出来源配置" });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("上传产出文件").setInputFiles({ name: "output.csv", mimeType: "text/csv", buffer: Buffer.from("日期,工号,项目名称,产出量\n2026-10-28,TEST001,启动测试,12") });
  await expect.poll(() => uploads).toBe(1);
  await expect(dialog.getByRole("button", { name: "跳过预览直接保存" })).toBeDisabled();
  releaseUpload();
  await expect(dialog.getByText("output.csv", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "跳过预览直接保存" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("link", { name: "打开管理文档" })).toBeVisible();
  expect(uploads).toBe(1);
  expect(writes).toBe(1);
});
