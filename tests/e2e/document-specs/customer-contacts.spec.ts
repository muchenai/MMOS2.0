import { expect, test } from "@playwright/test";
import { fullFinanceAccess } from "../../../apps/web-admin/src/test/financeFixtures";

for (const width of [1440, 390])
  test(`customer contacts, visits and project roles remain independent (${width})`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 950 });
    const company = { company_id: 12, customer_id: 7, short_name: "主体甲", full_name: "主体甲有限公司", status: "ACTIVE" };
    const customer = {
      field_access: fullFinanceAccess("customer"),
      customer_id: 7,
      customer_code: "KH7",
      customer_name: "客户甲",
      customer_full_name: "客户甲有限公司",
      taxpayer_id: "TAX7",
      invoice_project_name: "服务",
      tax_classification_code: "123",
      payment_terms_days: null,
      project_prefix: "KH7",
      status: "ACTIVE",
      requires_quotation_signing: true,
      version: 1,
    };
    const contact = {
      id: 11,
      customer_id: 7,
      customer_name: "客户甲",
      company_id: 12, company_snapshot: company,
      name: "张联系人",
      version: 1,
      can_edit: true,
      can_view_visits: true,
    };
    const visits: Record<string, unknown>[] = [];
    const writes: Record<string, unknown>[] = [];
    let created = false;
    let info = {
      project_id: 5,
      company_id: 12, company_snapshot: company, project_version: 1, can_change_company: false, can_view_information: true,
      version: 1,
      customer_type: null,
      customer_poc_ids: [],
      customer_pm_ids: [],
      resource_bp_ids: [],
      customer_poc: [],
      customer_pm: [],
      resource_bp: [],
      can_edit: true,
    };
    await page.route("**/api/v1/**", async (route) => {
      const req = route.request();
      const path = new URL(req.url()).pathname;
      if (path.endsWith("customer-company-options")) return route.fulfill({ json: { count: 1, items: [company] } });
      if (path.endsWith("customer-contacts/capabilities"))
        return route.fulfill({
          json: {
            can_view_all: true,
            can_manage: true,
            can_view_visits: true,
            can_manage_visits: true,
            can_manage_project_customers_all: true,
          },
        });
      if (path.endsWith("/customer-contacts")) {
        if (req.method() === "POST") {
          const body = req.postDataJSON();
          expect(body).toMatchObject({
            company_id: 12,
            name: "张联系人",
            idempotency_key: expect.any(String),
          });
          created = true;
          return route.fulfill({ json: contact });
        }
        return route.fulfill({
          json: { count: created ? 1 : 0, items: created ? [contact] : [] },
        });
      }
      if (path.endsWith("/customer-contacts/11/visits")) {
        if (req.method() === "POST") {
          const body = req.postDataJSON();
          visits.push({
            ...body,
            id: visits.length + 1,
            contact_id: 11,
            version: 1,
            actor_name: "增长同事",
            created_at: "2026-11-03T00:00:00Z",
            updated_at: "2026-11-03T00:00:00Z",
          });
          return route.fulfill({ json: visits.at(-1) });
        }
        return route.fulfill({ json: { count: visits.length, items: visits } });
      }
      if (path.endsWith("/visit-summary"))
        return route.fulfill({
          json: { last_visit_date: visits.length ? "2026-11-02" : null },
        });
      if (path.endsWith("/customer-contact-options"))
        return route.fulfill({
          json: {
            count: 3,
            items: [
              contact,
              { id: 12, name: "李联系人" },
              { id: 13, name: "王联系人" },
            ],
          },
        });
      if (path.endsWith("/customer-projects"))
        return route.fulfill({
          json: {
            count: 1,
            items: [{ ...info, project_name: "客户项目", project_code: "PR5" }],
          },
        });
      if (path.endsWith("/customer-information")) {
        if (req.method() === "PATCH") {
          const body = req.postDataJSON();
          writes.push(body);
          info = { ...info, ...body, version: info.version + 1 };
        }
        return route.fulfill({ json: info });
      }
      if (path.endsWith("/customers/7"))
        return route.fulfill({ json: customer });
      if (path.endsWith("/options/customers"))
        return route.fulfill({
          json: { count: 1, items: [{ id: 7, label: "客户甲" }] },
        });
      return route.fulfill({ json: { count: 0, items: [] } });
    });
    await page.goto("/src/test/browser/customer-contacts.html");
    await expect(page.getByText("是否需要签单", { exact: true })).toBeVisible();
    await expect(page.getByText("对接人", { exact: true })).toHaveCount(0);
    await page.getByRole("tab", { name: "客户联系人", exact: true }).click();
    await page.getByRole("button", { name: "新增联系人", exact: true }).click();
    const editor = page.getByRole("dialog", {
      name: "新增联系人",
      exact: true,
    });
    await editor.getByLabel("所属公司主体", { exact: true }).click();
    await page.locator(".ant-select-dropdown:visible").getByText("主体甲 · 主体甲有限公司", { exact: true }).click();
    await editor.getByLabel("姓名", { exact: true }).fill("张联系人");
    await editor
      .getByRole("button", { name: "保存联系人", exact: true })
      .click();
    await expect(editor).toHaveCount(0);
    await page.getByRole("button", { name: "张联系人", exact: true }).click();
    const detail = page.getByRole("dialog", { name: "张联系人", exact: true });
    await detail.getByRole("tab", { name: "拜访记录", exact: true }).click();
    await detail.getByRole("button", { name: "新增拜访", exact: true }).click();
    const visitEditor = page.getByRole("dialog", {
      name: "新增拜访",
      exact: true,
    });
    await visitEditor
      .getByLabel("实际拜访日期", { exact: true })
      .fill("2026-11-02");
    await visitEditor
      .getByLabel("实际拜访日期", { exact: true })
      .press("Enter");
    await visitEditor
      .getByLabel("拜访内容", { exact: true })
      .fill("确认需求范围");
    await visitEditor
      .getByLabel("下次拜访计划", { exact: true })
      .fill("下周三前");
    await visitEditor
      .getByRole("button", { name: "保存拜访", exact: true })
      .click();
    await expect(visitEditor).toHaveCount(0);
    await expect(detail.getByText("最近拜访日期 2026-11-02")).toBeVisible();
    expect(visits[0]).toMatchObject({
      visit_date: "2026-11-02",
      content: "确认需求范围",
      next_visit_ddl: "下周三前",
    });
    await detail.getByRole("button", { name: "关闭", exact: true }).click();
    await expect(detail).toHaveCount(0);
    await page.getByRole("tab", { name: "关联项目", exact: true }).click();
    await page
      .getByRole("button", { name: "查看项目客户信息", exact: true })
      .click();
    await page
      .getByRole("button", { name: "配置项目客户信息", exact: true })
      .click();
    const projectEditor = page.getByRole("dialog", {
      name: "配置项目客户信息",
      exact: true,
    });
    await projectEditor.getByLabel("客户POC", { exact: true }).click();
    for (const name of ["张联系人", "李联系人", "王联系人"])
      await page
        .locator(".ant-select-dropdown:visible")
        .getByText(name, { exact: true })
        .click();
    await projectEditor.getByLabel("客户POC", { exact: true }).press("Escape");
    await projectEditor
      .getByRole("button", { name: "保存客户信息", exact: true })
      .click();
    await expect(projectEditor).toHaveCount(0);
    expect(writes[0]).toEqual({
      version: 1,
      customer_type: null,
      customer_poc_ids: [11, 12, 13],
      customer_pm_ids: [],
      resource_bp_ids: [],
    });
  });


for (const width of [1440, 390])
  test(`company subject creation and responsive detail (${width})`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 950 });
    const access = fullFinanceAccess("customer");
    const fieldAccess = { ...access, short_name: access.customer_name, full_name: access.customer_full_name, company_code: access.customer_code };
    const companies: Record<string, unknown>[] = [];
    await page.route("**/api/v1/**", async route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path.endsWith("/customers/7")) return route.fulfill({ json: {
        customer_id: 7, customer_code: "KH7", customer_name: "客户甲", project_prefix: "C7", version: 1,
        requires_quotation_signing: true, field_access: access,
      } });
      if (path.endsWith("/customer-companies")) {
        if (request.method() === "POST") {
          const body = request.postDataJSON();
          expect(body).toMatchObject({ customer_id: 7, short_name: "公司甲", full_name: "公司甲有限公司", taxpayer_id: " test-Tax " });
          expect(body.idempotency_key).toBeTruthy();
          const company = { ...body, company_id: 12, company_code: "ZT12", customer_name: "客户甲", version: 1, status: "ACTIVE", created_at: "2026-11-10T00:00:00Z", field_access: fieldAccess, warnings: [], sync_status: "COMPLETE" };
          companies.push(company);
          return route.fulfill({ json: company });
        }
        return route.fulfill({ json: { count: companies.length, items: companies } });
      }
      return route.fulfill({ json: { count: 0, items: [] } });
    });
    await page.goto("/src/test/browser/customer-contacts.html");
    await page.getByRole("tab", { name: "公司主体", exact: true }).click();
    await page.getByRole("button", { name: "新增公司主体", exact: true }).click();
    const editor = page.getByRole("dialog", { name: "新增公司主体", exact: true });
    await editor.getByLabel("主体简称", { exact: true }).fill("公司甲");
    await editor.getByLabel("公司全称", { exact: true }).fill("公司甲有限公司");
    await editor.getByLabel("纳税人识别号", { exact: true }).fill(" test-Tax ");
    await editor.getByRole("button", { name: "保存主体", exact: true }).click();
    await expect(editor).toHaveCount(0);
    await page.getByRole("button", { name: "详情", exact: true }).click();
    const detail = page.getByRole("dialog", { name: "公司主体详情", exact: true });
    await expect(detail.getByText("公司甲有限公司", { exact: true })).toBeVisible();
    await expect(detail).toBeInViewport();
    await expect(detail).toHaveCSS("opacity", "1");
    const box = await detail.boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    await page.screenshot({ path: testInfo.outputPath(`company-detail-${width}.png`), fullPage: true, animations: "disabled" });
  });
