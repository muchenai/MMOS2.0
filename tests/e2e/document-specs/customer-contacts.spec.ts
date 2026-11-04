import { expect, test } from "@playwright/test";

for (const width of [1440, 390])
  test(`customer contacts, visits and project roles remain independent (${width})`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 950 });
    const customer = {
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
            customer_id: 7,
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
      .getByLabel("下次拜访 DDL", { exact: true })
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
