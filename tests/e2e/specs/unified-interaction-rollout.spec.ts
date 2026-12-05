import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";

const hrBase = "/api/v1/integrations/feishu/approvals";
const base = "/api/v1/annotation-projects/";
const sections = [
  ["probation", "PROBATION_CONVERSION", "转正", "转正详情"],
  ["transfer", "POSITION_TRANSFER", "调岗", "岗位变动详情"],
  ["resignation", "RESIGNATION", "离职", "离职详情"],
] as const;

for (const width of [1440, 390]) {
  for (const [slug, type, label, detailTitle] of sections) {
    test(`${label} retains private filters and supports row navigation at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 960 });
      const guard = await pearlBlueApi(page);
      const requests: URL[] = [];
      let denied = false;
      const serial = `SYNTH-${slug}-` + "超长审批编号".repeat(20);
      const row = { instance_code: `SYNTH-${slug}`, latest_event_id: 1, serial_number: serial,
        approval_type: type, person_id: null, employee_no: "SYNTH001", person_name: "合成测试人员".repeat(20),
        feishu_status: "PENDING", erp_status: "OBSERVED", metadata_status: "READ", metadata_error_code: "",
        occurred_at: null, received_at: "2026-11-06T01:00:00Z", effective_at: null, personnel_change_ids: [],
        read_only: true, can_retry_execution: false, execution_error: "仅合成数据演练".repeat(30) };
      await page.route("**/api/**", route => {
        const url = new URL(route.request().url());
        if (route.request().method() !== "GET") return route.fallback();
        if (url.pathname === "/api/v1/integrations/feishu/hr-approval-definitions" && denied)
          return route.fulfill({ status: 403, json: { detail: "synthetic denial" } });
        if (url.pathname === hrBase) {
          requests.push(url);
          return route.fulfill({ status: denied ? 403 : 200, json: denied ? { detail: "synthetic denial" } :
            { count: 41, items: [row], summary: { OBSERVED: 41 }, statistics: { pending: 41, approved: 0, waiting: 0, needs_attention: 0, observed: 41 } } });
        }
        if (url.pathname === `${hrBase}/${row.instance_code}`)
          return route.fulfill({ json: { ...row, target: {}, timeline: [], unprocessed_reason: "仅合成数据" } });
        return route.fallback();
      });
      await page.goto(`/hr-approvals/${slug}`);
      const search = page.getByRole("searchbox", { name: "搜索审批" });
      await search.fill("隔离搜索");
      await search.press("Enter");
      await page.getByRole("combobox", { name: "飞书审批状态" }).click();
      await page.locator(".ant-select-item-option-content").getByText("待审批", { exact: true }).click();
      await page.locator(".ant-pagination-item-2").click();
      await expect.poll(() => requests.at(-1)?.searchParams.get("offset")).toBe("20");
      const tableRow = page.getByRole("row").filter({ hasText: serial });
      await expect(tableRow).toBeVisible();
      expect(await tableRow.locator("td.ant-table-cell-ellipsis").evaluateAll(cells => cells.length >= 3 && cells.every(cell => {
        const style = getComputedStyle(cell);
        return style.overflow === "hidden" && style.textOverflow === "ellipsis";
      }))).toBe(true);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
      await tableRow.focus();
      await tableRow.press("Enter");
      await expect(page).toHaveURL(new RegExp(`/hr-approvals/SYNTH-${slug}$`));
      await expect(page.getByRole("heading", { name: detailTitle })).toBeVisible();
      await expect(page.getByText(row.person_name, { exact: true })).toBeVisible();
      await expect(page.getByText(row.execution_error, { exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
      await page.getByRole("button", { name: "返回审批列表" }).click();
      await expect(search).toHaveValue("隔离搜索");
      await expect(page.locator(".ant-pagination-item-2")).toHaveClass(/ant-pagination-item-active/);
      expect(requests.at(-1)?.searchParams.get("approval_type")).toBe(type);
      expect(requests.at(-1)?.searchParams.get("feishu_status")).toBe("PENDING");
      await page.screenshot({ path: test.info().outputPath(`${slug}-${width}.png`), fullPage: true, animations: "disabled" });
      denied = true;
      await search.fill("撤权后搜索");
      await search.press("Enter");
      await expect(page.getByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
      await expect(tableRow).toHaveCount(0);
      expect(guard.unexpected).toEqual([]);
      expect(guard.errors).toEqual([]);
    });
  }

  test(`acceptance name controls and route return retain filters at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await pearlBlueApi(page);
    const name = "合成长名称验收项目".repeat(25);
    const requests: URL[] = [];
    let denied = false;
    const batch = { flow_revision: 1, acceptance_id: 1, project_id: 12, project_code: "SYNTH-P012", project_name: name,
      project_status: "OPERATING", sequence: 2, title: "合成验收批次", delivery_scope: "100条", amount: "120.00",
      material_url: "", is_final: false, status: "INTERNAL_APPROVED", version: 4, submission_number: 2,
      evidence_url: "", confirmed_on: null, recorded_by_id: 1, recorded_by_name: "测试人员", evidence_file_name: "",
      acceptance_file_name: "", created_at: "2026-11-06T01:00:00Z", updated_at: "2026-11-06T01:00:00Z",
      can_edit: false, can_submit: false, can_review: false, can_approve: false, can_return: false,
      can_customer_return: false, can_view_history: false, can_confirm: false, can_void: false, revisions: [],
      workflow_version: 1, acceptance_url: "", billing_error_code: "", can_retry_billing: false, can_withdraw: false,
      quantity_description: "", remarks: "", invoice_status: "NOT_APPLICABLE", receipt_status: "NOT_APPLICABLE" };
    await page.route("**/api/**", route => {
      const url = new URL(route.request().url());
      if (route.request().method() !== "GET") return route.fallback();
      if (url.pathname === `${base}capabilities`) return route.fulfill({ json: { ...legacyCapabilities,
        permissions_mode: "GRANULAR", can_view_projects: true,
        operations: { "annotation.view_project": true, "annotation.view_acceptance": true } } });
      if (url.pathname === `${base}acceptances`) {
        requests.push(url);
        return route.fulfill({ status: denied ? 403 : 200, json: denied ? { detail: "synthetic denial" } : { count: 41, items: [batch], summary: { INTERNAL_APPROVED: 41 } } });
      }
      if (url.pathname === `${base}acceptances/1`) return route.fulfill({ json: batch });
      if (url.pathname === `${base}projects`) return route.fulfill({ json: { count: 1, items: [{ ...projectFixture, project_id: 12, project_name: name, project_code: "SYNTH-P012" }] } });
      if (url.pathname === `${base}projects/12`) return route.fulfill({ json: { ...projectFixture, project_id: 12, project_name: name, status: "OPERATING", can_view_history: false, can_view_trial: false } });
      return route.fallback();
    });
    await page.goto("/acceptances");
    const search = page.getByPlaceholder("搜索验收编号、项目、客户、PM");
    await search.fill("验收筛选");
    await search.press("Enter");
    await page.locator(".ant-pagination-item-2").click();
    const row = page.getByRole("row").filter({ hasText: "合成验收批次" });
    await row.locator(".commercial-project-link").hover();
    await expect(page.getByRole("tooltip")).toContainText(name);
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await row.getByRole("button", { name: "复制项目名称" }).click();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(name);
    await expect(page.getByRole("region", { name: "项目全名" })).toHaveCount(0);
    await row.focus();
    await row.press("Enter");
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("button", { name: /Close|关闭/ }).click();
    await expect(search).toHaveValue("验收筛选");
    await row.getByRole("button", { name, exact: true }).click();
    await expect(page).toHaveURL(/\/projects\/12$/);
    await page.getByRole("button", { name: "返回验收列表" }).click();
    await expect(search).toHaveValue("验收筛选");
    await expect(page.locator(".ant-pagination-item-2")).toHaveClass(/ant-pagination-item-active/);
    expect(requests.at(-1)?.searchParams.get("offset")).toBe("20");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
    await page.screenshot({ path: test.info().outputPath(`acceptance-${width}.png`), fullPage: true, animations: "disabled" });
    denied = true;
    await search.fill("撤权后搜索");
    await search.press("Enter");
    await expect(page.getByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
    await expect(row).toHaveCount(0);
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}
