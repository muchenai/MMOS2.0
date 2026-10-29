import { expect, test } from "@playwright/test";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";

for (const width of [1440, 390]) {
  test(`PM opens missing startup material from personal inbox (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    let saved = false;
    let writes = 0;
    let failedCommand: unknown;
    let projectReads = 0;
    await page.route("**/api/v1/**", async route => {
      const path = new URL(route.request().url()).pathname;
      if (route.request().method() === "POST") {
        if (path.endsWith("/output-config/preview")) return route.fulfill({ json: {
          actual_columns: ["日期", "工号", "项目名称", "实际产量", "备注"], canonical_columns: ["日期", "工号", "项目名称", "产出量", "有效产出量"], mapped_columns: ["日期", "工号", "项目名称"], missing_columns: ["产出量", "有效产出量"], field_mapping: {}, suggested_mapping: { 产出量: "实际产量" },
        } });
        if (path.endsWith("/startup/documents")) {
          const body = route.request().postDataJSON();
          expect(body.management_url).toBe("https://example.com/manage");
          expect(body.output.table_url).toBe("https://tenant.feishu.cn/sheets/book?sheet=quality");
          expect(body.output.field_mapping).toEqual({ 产出量: "实际产量" });
          expect(body.output.mapping_confirmed).toBe(true);
          expect(body.output.version).toBe(0);
          expect(body.version).toBe(4);
          writes++;
          if (writes === 1) {
            failedCommand = body;
            return route.fulfill({ status: 422, json: { detail: "来源暂时无法读取，资料尚未保存" } });
          }
          expect(body).toEqual(failedCommand);
          saved = true;
          return route.fulfill({ json: { project_id: 7, project_version: 5, flow_revision: 7, project_status: "WAITING_START", links: {}, missing_conditions: ["QUOTATION"], management_document_url: body.management_url, progression_status: "COMPLETE", can_submit_management: true, can_manage_output: true } });
        }
        if (!path.endsWith("/output-config/source-options")) return route.fulfill({ status: 405, json: {} });
        return route.fulfill({ json: { options: [
          { label: "标注产出", canonical_url: "https://tenant.feishu.cn/sheets/book?sheet=output", resource_kind: "SHEETS", document_id: "book", table_id: "output", view_id: "" },
          { label: "质检产出", canonical_url: "https://tenant.feishu.cn/sheets/book?sheet=quality", resource_kind: "SHEETS", document_id: "book", table_id: "quality", view_id: "" },
        ] } });
      }
      expect(route.request().method()).not.toBe("PUT");
      if (path.endsWith("/projects/7")) projectReads++;
      const detail = {
        project_id: 7, project_version: saved ? 5 : 4, flow_revision: 7,
        project_status: "WAITING_START", first_started_at: null,
        management_document_url: saved ? "https://example.com/manage" : "",
        links: saved ? { OUTPUT: { url: "https://tenant.feishu.cn/sheets/book?sheet=quality", submitted_at: "2026-10-26T10:00:00Z", submitted_by_id: 1, validated: true } } : {},
        missing_conditions: saved ? ["MANAGEMENT"] : ["MANAGEMENT", "OUTPUT"],
        progression_status: "COMPLETE", can_submit: true, can_submit_management: true, can_manage_output: true, can_view_output: true,
      };
      const json = path.endsWith("/iam/session")
        ? { authenticated: true, configured: true, user: { id: 1, display_name: "测试PM", employee_no: "TEST001", permissions: [] } }
        : path.endsWith("/capabilities") ? { ...legacyCapabilities, can_view_projects: true, can_edit_projects: true }
        : path.endsWith("/todos/count") ? { count: saved ? 1 : 2 }
        : path.endsWith("/project-work-items") ? { count: 1, items: [{
          id: 3, project_id: 7, project_code: "C007", project_name: "启动测试",
          kind: "STARTUP_OUTPUT", title: "配置产出表", status: "OPEN",
          created_at: "2026-10-26T10:00:00Z", completed_at: null, target_url: "/projects/7/startup/OUTPUT",
        }] }
        : /\/startup(?:\/links)?$/.test(path) ? detail
        : path.endsWith("/output-config") ? { project_id: 7, version: saved ? 1 : 0, table_url: saved ? "https://tenant.feishu.cn/sheets/book?sheet=quality" : "", kind: "FEISHU", status: saved ? "CONFIGURED" : "UNCONFIGURED", can_edit: true, present_columns: ["日期", "工号"], missing_columns: [], field_mapping: {}, validated_at: saved ? "2026-10-26T10:00:00Z" : null }
        : path.endsWith("/projects/7") ? { ...projectFixture, project_id: 7, project_name: "启动测试", flow_revision: 7, status: "WAITING_START" }
        : { count: 0, items: [] };
      await route.fulfill({ json });
    });
    await page.goto("/todos");
    await expect(page.getByRole("button", { name: "待办，2 项待处理" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.getByRole("button", { name: "去填写", exact: true }).click();
    await expect(page).toHaveURL(/\/projects\/7\/startup\/OUTPUT$/);
    await expect(page.getByRole("tab", { name: "文档与附件", exact: true })).toHaveAttribute("aria-selected", "true");
    const input = page.getByLabel("飞书产出表格链接", { exact: true });
    await expect(input).toBeFocused();
    await page.locator(".project-documents-body").evaluate(element => { element.scrollTop = 0; });
    await page.screenshot({ path: `../../scratch/startup-documents-initial-${width}.png`, fullPage: true, animations: "disabled" });
    await input.fill("https://tenant.feishu.cn/sheets/book");
    await page.getByRole("button", { name: "读取子表或视图", exact: true }).click();
    await page.getByLabel("选择子表或视图", { exact: true }).click();
    await page.getByText("质检产出", { exact: true }).click();
    await page.getByLabel("项目管理文档链接", { exact: true }).fill("https://example.com/manage");
    await page.getByRole("button", { name: "预览字段", exact: true }).click();
    const table = page.getByRole("table", { name: "字段预览与映射" });
    await expect(table.getByRole("columnheader", { name: "系统字段" })).toBeVisible();
    await expect(table.getByRole("rowheader", { name: "日期" })).toHaveCount(0);
    await page.getByRole("button", { name: "采用建议映射", exact: true }).click();
    await page.getByLabel("确认使用以上字段映射", { exact: true }).check();
    await expect(page.getByRole("dialog")).toHaveCount(1);
    const footer = page.locator(".project-documents-footer");
    const before = await footer.boundingBox();
    expect(before!.y + before!.height).toBeLessThanOrEqual(900);
    await page.locator(".project-documents-body").evaluate(element => { element.scrollTop = element.scrollHeight; });
    expect(await footer.boundingBox()).toEqual(before);
    expect(await page.getByRole("dialog").evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    await page.screenshot({ path: `../../scratch/startup-documents-${width}.png`, fullPage: true, animations: "disabled" });
    const settledFooter = await footer.boundingBox();
    expect(settledFooter!.y + settledFooter!.height).toBeLessThanOrEqual(900);
    await page.getByRole("button", { name: "保存资料", exact: true }).click();
    await expect(page.getByText("来源暂时无法读取，资料尚未保存", { exact: true })).toBeVisible();
    await expect(page.getByLabel("项目管理文档链接", { exact: true })).toHaveValue("https://example.com/manage");
    await expect(input).toHaveValue("https://tenant.feishu.cn/sheets/book");
    await expect(page.getByRole("region", { name: "产出表配置" }).getByText("质检产出", { exact: true })).toBeVisible();
    expect(projectReads).toBe(1);
    await page.getByRole("button", { name: "保存资料", exact: true }).click();
    await expect(page.getByRole("button", { name: "待办，1 项待处理" })).toBeVisible();
    await expect(page.getByRole("dialog", { name: "维护文档" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "打开管理文档" })).toBeVisible();
    expect(writes).toBe(2);
    expect(projectReads).toBe(2);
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
    if (route.request().method() === "POST") {
      if (path.endsWith("/integrations/files")) {
        uploads++;
        expect(route.request().headers()["content-type"]).toContain("multipart/form-data");
        expect(route.request().postDataBuffer()?.toString()).toContain('filename="output.csv"');
        await uploadReady;
        return route.fulfill({ json: { file_id: 19, original_name: "output.csv" } });
      }
      expect(path.endsWith("/startup/documents")).toBe(true);
      expect(route.request().postDataJSON()).toEqual({ version: 4, idempotency_key: expect.any(String), output: { version: 0, kind: "FILE", table_url: "", file_id: 19, sheet_name: "", mapping_confirmed: false } });
      writes++;
      return route.fulfill({ json: { ...detail, project_version: 5, missing_conditions: ["QUOTATION"] } });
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
  await expect(page.getByRole("link", { name: "查看当前管理文档" })).toBeVisible();
  await page.getByLabel("上传产出文件").setInputFiles({ name: "output.csv", mimeType: "text/csv", buffer: Buffer.from("日期,工号,项目名称,产出量\n2026-10-28,TEST001,启动测试,12") });
  await expect.poll(() => uploads).toBe(1);
  await expect(page.getByRole("button", { name: "保存资料" })).toBeDisabled();
  releaseUpload();
  await expect(page.getByText("output.csv", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "保存资料" }).click();
  await expect(page.getByRole("dialog", { name: "维护文档" })).toHaveCount(0);
  expect(uploads).toBe(1);
  expect(writes).toBe(1);
});
