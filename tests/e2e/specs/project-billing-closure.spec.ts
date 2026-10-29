import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";

test("zero-amount billing closes the project while receipt entry remains available", async ({ page }, testInfo) => {
  const guard = await pearlBlueApi(page);
  const writes: unknown[] = [];
  let closed = false;
  const project = {
    ...projectFixture, project_id: 12, project_code: "SYNTH-CLOSE-12", project_name: "合成零金额结项项目",
    commercial_workflow_version: 2, can_view_history: true,
    can_view_settlement_invoice: true, can_view_settlement_receipt: true,
  };
  const request = {
    id: 7, project_id: 12, project_code: project.project_code, project_name: project.project_name,
    customer_name: "合成客户", pm_name: "合成项目经理", batch_id: 8, acceptance_no: "SYNTH-ACCEPT-8",
    amount: "0.00", current_target_amount: "0.00", is_final: true,
    period_start: "2026-10-01", period_end: "2026-10-07", approved_at: "2026-10-08T00:00:00Z",
    evidence_file_id: null, created_at: "2026-10-08T00:00:00Z", receipt_status: "NOT_APPLICABLE",
  };
  // Every API request is intercepted; only this synthetic write is allowed above the fail-closed fixture.
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === "POST" && path === "/api/v1/annotation-projects/billing-requests/7/complete-zero") {
      writes.push(route.request().postDataJSON());
      closed = true;
      return route.fulfill({ json: { ...request, status: "COMPLETED", can_complete_zero: false, invoice_status: "NO_INVOICE_REQUIRED", completed_at: "2026-10-22T00:00:00Z" } });
    }
    if (route.request().method() !== "GET") return route.fallback();
    if (path.endsWith("/capabilities")) return route.fulfill({ json: {
      ...legacyCapabilities, permissions_mode: "GRANULAR", operations: {
        "annotation.view_project": true, "annotation.create_acceptance": true,
        "annotation.view_settlement_invoice": true, "annotation.view_settlement_receipt": true,
        "annotation.create_settlement_receipt": true,
      },
    } });
    if (path === "/api/v1/annotation-projects/projects/12") return route.fulfill({ json: {
      ...project, status: closed ? "CLOSED" : "DELIVERY_COMPLETED", version: closed ? 2 : 1,
      can_create_acceptance: !closed,
    } });
    if (path.endsWith("/billing-requests")) return route.fulfill({ json: {
      count: 1, summary: { ALL: 1, PENDING: closed ? 0 : 1, COMPLETED: closed ? 1 : 0 }, items: [{
        ...request, status: closed ? "COMPLETED" : "PENDING", can_complete_zero: !closed,
        invoice_status: closed ? "NO_INVOICE_REQUIRED" : "PENDING", completed_at: closed ? "2026-10-22T00:00:00Z" : null,
      }],
    } });
    if (path.endsWith("/settlement/invoices") || path.endsWith("/settlement/receipts")) return route.fulfill({ json: { count: 0, items: [] } });
    return route.fallback();
  });

  await page.goto("/projects/12/finance");
  const summary = page.getByRole("region", { name: "项目摘要" });
  await expect(summary.getByText("业务交付完成", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "发起验收", exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "待开票事项", exact: true }).click();
  await page.getByRole("button", { name: "确认无需开票", exact: true }).click();
  await page.getByRole("dialog").getByLabel("处理原因", { exact: true }).fill("合成零金额无需开票");
  await page.getByRole("dialog").getByRole("button", { name: /^确\s*定$/ }).click();
  await expect(summary.getByText("项目结束", { exact: true })).toBeVisible();
  await expect(summary.getByText("业务交付完成", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /发起验收|新增验收批次/ })).toHaveCount(0);
  await page.getByRole("button", { name: "更多操作", exact: true }).click();
  await expect(page.getByRole("menuitem", { name: "状态记录", exact: true })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: /验收/ })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "收款台账", exact: true }).click();
  await expect(page.getByRole("button", { name: "登记收款", exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("project-ended-receipt-entry.png"), fullPage: true });
  await page.getByRole("button", { name: "登记收款", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "登记收款", exact: true })).toBeVisible();
  await expect(page.getByRole("dialog").getByLabel("项目", { exact: true })).toHaveValue("12");
  expect(writes).toEqual([{ reason: "合成零金额无需开票" }]);
  expect(guard.unexpected).toEqual([]);
  expect(guard.errors).toEqual([]);
});
