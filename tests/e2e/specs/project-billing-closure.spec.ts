import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";
import { fullFinanceAccess } from "../../../apps/web-admin/src/test/financeFixtures";

test("zero-amount billing closes the project while receipt entry remains available", async ({ page }, testInfo) => {
  const guard = await pearlBlueApi(page);
  const writes: unknown[] = [];
  let closed = false;
  const project = {
    ...projectFixture, project_id: 12, project_code: "SYNTH-CLOSE-12", project_name: "合成零金额结项项目",
    commercial_workflow_version: 2, can_view_history: true,
    can_view_settlement_invoice: true, can_view_settlement_receipt: true,
  };
  const application = () => ({
    id: 7, version: closed ? 2 : 1, status: closed ? "COMPLETED_ZERO" : "SUBMITTED",
    company_id: null, company_snapshot: {}, company_confirmed: false, company_confirmed_at: null, company_confirmed_by_id: null,
    can_confirm_company: false, customer_name: "合成客户", total_amount: "0.00", reason: "",
    closed_reason: closed ? "合成零金额无需开票" : "",
    members: [{
      batch_id: 8, acceptance_id: 8, version: 1, project_id: 12,
      project_code: project.project_code, project_name: project.project_name,
      acceptance_no: "SYNTH-ACCEPT-8", amount: "0.00", target_amount: "0.00",
      customer_id: 1, company_id: null, company_snapshot: {}, customer_name: "合成客户",
      evidence_file_id: null, acceptance_file_id: null,
      field_access: fullFinanceAccess("invoice"),
    }],
    application_history: [],
    can_return: !closed, can_create_invoice: false, can_complete_zero: !closed, can_cancel: false,
    needs_reconfirmation: false, reconfirmation_reason: "",
    field_access: fullFinanceAccess("invoice"),
  });
  // Every API request is intercepted; only this synthetic write is allowed above the fail-closed fixture.
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === "POST" && path === "/api/v1/annotation-projects/finance/billing-applications/7/complete-zero") {
      writes.push(route.request().postDataJSON());
      closed = true;
      return route.fulfill({ json: application() });
    }
    if (route.request().method() !== "GET") return route.fallback();
    if (path.endsWith("/capabilities")) return route.fulfill({ json: {
      ...legacyCapabilities, finance_access: true, permissions_mode: "GRANULAR", operations: {
        "annotation.view_project": true, "annotation.create_acceptance": true,
        "annotation.view_settlement_invoice": true, "annotation.create_settlement_invoice": true,
        "annotation.view_settlement_receipt": true, "annotation.create_settlement_receipt": true,
        "annotation.create_cash_entry": true,
      },
    } });
    if (path === "/api/v1/annotation-projects/projects/12") return route.fulfill({ json: {
      ...project, status: closed ? "CLOSED" : "DELIVERY_COMPLETED", version: closed ? 2 : 1,
      can_create_acceptance: !closed,
    } });
    if (path.endsWith("/invoice-matters")) return route.fulfill({ json: {
      count: 1, items: [{
        key: "APPLICATION:7", source_type: "APPLICATION", source_id: 7,
        target_url: "/finance/billing-applications/7",
        status: closed ? "COMPLETED" : "PENDING", source_status: closed ? "COMPLETED_ZERO" : "SUBMITTED",
        total_amount: "0.00", customer_name: "合成客户", company_snapshot: {},
        created_at: "2026-10-08T00:00:00Z",
        members: [{ project_name: project.project_name, acceptance_no: "SYNTH-ACCEPT-8" }],
      }],
    } });
    if (path === "/api/v1/annotation-projects/finance/billing-applications/7") return route.fulfill({ json: application() });
    if (path.endsWith("/settlement/invoices") || path.endsWith("/settlement/receipts")) return route.fulfill({ json: { count: 0, items: [] } });
    return route.fallback();
  });

  await page.goto("/projects/12/finance");
  const summary = page.getByRole("region", { name: "项目摘要" });
  await expect(summary.getByText("业务交付完成", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "发起验收", exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "开票申请", exact: true }).click();
  await page.getByRole("button", { name: "查看详情", exact: true }).click();
  await expect(page).toHaveURL(/\/finance\/billing-applications\/7/);
  await page.getByRole("button", { name: "无需开票", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "确认无需开票" });
  await dialog.getByLabel("处理原因", { exact: true }).fill("合成零金额无需开票");
  await dialog.getByRole("button", { name: "确认无需开票", exact: true }).click();
  await expect(page.getByText("无需开票", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "无需开票", exact: true })).toHaveCount(0);
  await page.goto("/projects/12/finance");
  await expect(summary.getByText("项目结束", { exact: true })).toBeVisible();
  await expect(summary.getByText("业务交付完成", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /发起验收|新增验收批次/ })).toHaveCount(0);
  await page.getByRole("button", { name: "更多操作", exact: true }).click();
  await expect(page.getByRole("menuitem", { name: "状态记录", exact: true })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: /验收/ })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "回款", exact: true }).click();
  await expect(page.getByRole("button", { name: "前往日记账登记收入", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "登记收款", exact: true })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("project-ended-receipt-entry.png"), fullPage: true });
  expect(writes).toEqual([{ version: 1, reason: "合成零金额无需开票", idempotency_key: expect.any(String) }]);
  expect(guard.unexpected).toEqual([]);
  expect(guard.errors).toEqual([]);
});
