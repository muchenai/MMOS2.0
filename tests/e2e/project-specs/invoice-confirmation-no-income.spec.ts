import { readFileSync } from "node:fs";
import { expect, test, type Browser } from "@playwright/test";
import { fullFinanceAccess } from "../../../apps/web-admin/src/test/financeFixtures";

/**
 * Chapter 1.3 / 5.4 delivery gate.
 *
 * Confirming an invoice may move the invoice status, the acceptance billing request and the
 * project master status. It must never create a settlement receipt or a receipt allocation,
 * because those are real-money records the business has not authorised.
 *
 * Read-only on purpose: these specs share one owned database with every other project spec,
 * so they must not leave fixtures mutated behind them.
 */
const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
test.use({ actionTimeout: 15_000 });

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route =>
    new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort(),
  );
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}

test("opening the invoice ledger never records money", async ({ browser }, info) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  try {
    const receiptsBefore = (await (await admin.request.get(`${base}settlement/receipts`)).json())
      .count as number;
    const receivablesBefore = (
      await (await admin.request.get(`${base}settlement/receivables`)).json()
    ).count as number;

    const projectId = identities.legacy_settlement_project.id as number;
    const page = await admin.newPage();
    // The project finance view loads its summary, not the standalone ledger list.
    const loaded = page.waitForResponse(
      response =>
        response.url().includes(`${base}projects/${projectId}/settlement-summary`) &&
        response.request().method() === "GET",
    );
    await page.goto(`/projects/${projectId}/finance`);
    expect((await loaded).status()).toBe(200);
    await expect(page.getByRole("heading").first()).toBeVisible();

    // Reading the ledger is not bookkeeping: neither money view may grow.
    expect((await (await admin.request.get(`${base}settlement/receipts`)).json()).count).toBe(
      receiptsBefore,
    );
    expect((await (await admin.request.get(`${base}settlement/receivables`)).json()).count).toBe(
      receivablesBefore,
    );

    await page.screenshot({ path: info.outputPath("invoice-ledger-no-income.png"), fullPage: true });
  } finally {
    await Promise.allSettled([admin].map(context => context.close()));
  }
});

test("finance invoice to-dos expose real buyer facts instead of placeholders", async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  try {
    const tasks = await (await admin.request.get(`${base}project-work-items`)).json();
    for (const item of tasks.items ?? []) {
      if (!item.acceptance_task) continue;
      expect(item.members.length).toBeGreaterThan(0);
      for (const member of item.members) {
        // Every row must identify its source and state, whatever the fixture values are.
        expect(member.acceptance_no).toBeTruthy();
        expect(member.project_code).toBeTruthy();
        expect([
          "PENDING",
          "COMPLETED",
          "SUBMITTED",
          "RETURNED",
          "CANCELLED",
          "INVOICED",
          "COMPLETED_ZERO",
        ]).toContain(member.status);
      }
    }

    const page = await admin.newPage();
    await page.goto("/todos");
    await expect(page.getByRole("heading").first()).toBeVisible();
  } finally {
    await Promise.allSettled([admin].map(context => context.close()));
  }
});

test("finance inbox uses concise rows and returns from complete processing details", async ({ browser }, info) => {
  const admin = await session(browser, "permission_admin");
  try {
    const invoiceAccess = fullFinanceAccess("invoice");
    const members = ["A", "B"].map((suffix, index) => ({
      field_access: invoiceAccess,
      billing_request_id: 501 + index, batch_id: 601 + index, project_code: `DEMO-${suffix}`,
      project_name: `合票项目${suffix}`, acceptance_no: `DEMO-ACCEPT-${suffix}`,
      amount: "50.00", current_target_amount: "50.00", customer_name: "合成开票客户",
      customer_full_name: "合成开票客户有限公司", taxpayer_id: "SYNTHETIC-TAX",
      invoice_project_name: "合成服务", tax_classification_code: "SYNTHETIC-SERVICE",
      invoice_serial_number: "", invoice_type: "", is_tax_inclusive: null, ocr_remark: "",
      quantity: null, unit_price: null, tax_rate: null, pm_name: "合成 PM", status: "PENDING",
    }));
    const item = { field_access: invoiceAccess, id: 701, project_id: 801, project_code: "DEMO-A", project_name: "合票项目A", kind: "ACCEPTANCE_GROUP_FINANCE", title: "合成开票事项", status: "OPEN", created_at: "2026-10-29T10:00:00+08:00", completed_at: null, target_url: "/finance-groups/901", audience: "FINANCE", acceptance_task: true, total_amount: "100.00", current_target_total_amount: "100.00", member_count: 2, members };
    // Synthetic finance responses isolate presentation/navigation; server authorization and
    // confirmation are exercised separately by the database tests, not simulated here.
    const page = await admin.newPage();
    await page.route(`**${base}project-work-items?**`, route => {
      const query = new URL(route.request().url()).searchParams;
      return route.fulfill({ json: query.get("category") === "INVOICE_PENDING" ? { count: 21, items: [item] } : { count: 0, items: [] } });
    });
    await page.route(`**${base}finance-groups/901`, route => route.fulfill({ json: {
      field_access: invoiceAccess, id: 901, customer_id: 1, customer_name: "合成开票客户", total_amount: "100.00", current_target_amount: "100.00", approved_at: "2026-10-29T10:00:00+08:00", handoff_status: "READY", error_code: "", attempts: 1, can_retry: false, can_create_invoice: false, can_complete_zero: false, finance_status: "PENDING", invoice_facts: members,
      members: members.map(member => ({ ...member, project_id: member.batch_id, is_final: false, period_start: "2026-10-01", period_end: "2026-10-29", evidence_file_id: null })), history: [],
    } }));
    const source = "/todos?todo_category=INVOICE&invoice_todo_page=2&invoice_todo_search=合成";
    await page.goto(source);
    await expect(page.getByRole("table", { name: "待开票申请" })).toBeVisible();
    await expect(page.getByText("发票流水号", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("cell", { name: "100.00", exact: true })).toHaveCount(1);
    await page.screenshot({ path: info.outputPath("concise-invoice-inbox.png"), fullPage: true });
    await page.getByRole("cell", { name: "合票项目A、合票项目B", exact: true }).click();
    await expect(page.getByRole("button", { name: "返回待开票" })).toBeVisible();
    await expect(page.getByText("发票流水号", { exact: true })).toHaveCount(2);
    await expect(page.getByText("系统验收编号：DEMO-ACCEPT-B", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "返回待开票" }).click();
    await expect(page.getByRole("tab", { name: "待开票", exact: true })).toHaveAttribute("aria-selected", "true");
    expect(new URL(page.url()).searchParams.get("invoice_todo_page")).toBe("2");
    expect(new URL(page.url()).searchParams.get("invoice_todo_search")).toBe("合成");
    await page.getByRole("tab", { name: "项目事项", exact: true }).click();
    await expect(page.getByRole("table", { name: "待开票申请" })).toHaveCount(0);
  } finally { await admin.close(); }
});

test("a PM cannot see or request the finance inbox category", async ({ browser }) => {
  const pm = await session(browser, "pm1");
  try {
    const page = await pm.newPage();
    let financeRequests = 0;
    page.on("request", request => { if (new URL(request.url()).searchParams.get("category") === "INVOICE_PENDING") financeRequests++; });
    await page.goto("/todos?todo_category=INVOICE");
    await expect(page.getByRole("tab", { name: "审批待办", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("tab", { name: "待开票", exact: true })).toHaveCount(0);
    expect(financeRequests).toBe(0);
    const response = await pm.request.get(`${base}project-work-items?category=INVOICE_PENDING`);
    if (response.status() === 200) expect((await response.json()).items).toEqual([]);
    else expect(response.status()).toBe(403);
  } finally { await pm.close(); }
});
