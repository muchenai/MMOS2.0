import { expect, test } from "@playwright/test";

for (const submit of [true, false]) test(`quotation ${submit ? "submit" : "draft save"} works without secure-context UUID and retries with the same key`, async ({ page }) => {
  // The LAN HTTP browser has getRandomValues but no randomUUID. Simulate that
  // capability on localhost too so this regression runs in the normal suite.
  await page.addInitScript(() => Object.defineProperty(crypto, "randomUUID", { value: undefined, configurable: true }));
  const requests: Record<string, unknown>[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => { errors.push(error.message); console.log(`Quotation client error: ${error.message}`); });
  const capabilities = { can_create: true, can_edit: false, can_submit: true, can_review: false, can_requote: false };
  const source = { project_id: 12, project_name: "HTTP 报价回归项目", project_code: "LAN-012", customer_name: "合成客户", requirement_pricing_method: "计件" };
  let quote: Record<string, unknown> | null = null;
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (route.request().method() === "POST" && path.endsWith("/quotations")) {
      const body = route.request().postDataJSON();
      requests.push(body);
      if (requests.length === 1) return route.fulfill({ status: 500, json: { detail: "模拟报价接口失败，请重试" } });
      quote = { ...body, quote_id: 31, version: 1, round: 1, status: submit ? "SUBMITTED" : "DRAFT", submitted_round_count: submit ? 1 : 0, events: [], capabilities: { ...capabilities, can_create: false, can_edit: !submit } };
      return route.fulfill({ json: quote });
    }
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, user: { id: 1, display_name: "测试 PM", employee_no: "E001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "LEGACY", can_view_projects: true, person_id: 7 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/quotation-context")) json = { project_id: 12, eligible: true, blocked_reason: "", source, latest_quote: quote, history: [], capabilities: quote?.capabilities ?? capabilities };
    else if (path.endsWith("/projects/12")) json = { project_id: 12, status: "QUOTING", lifecycle_actions: [] };
    else return route.fulfill({ status: 404, json: {} });
    await route.fulfill({ json });
  });
  await page.goto("/quotations/12/edit");
  expect(await page.evaluate(() => typeof crypto.randomUUID)).toBe("undefined");
  await page.getByLabel("单价", { exact: true }).fill("1.123456");
  await page.getByLabel("项目计划", { exact: true }).fill("保留未提交资料");
  // Ant Design's collapsed loading icon can retain its accessible "loading"
  // label during exit; match the exact visible action, still requiring a button.
  const button = page.getByRole("button").filter({ hasText: submit ? /^提交项目报价$/ : /^保存草稿$/ });
  await button.click();
  await expect(page.getByText("模拟报价接口失败，请重试", { exact: true })).toBeVisible();
  await expect(page.getByLabel("单价", { exact: true })).toHaveValue("1.123456");
  await expect(button).toBeEnabled();
  await button.click();
  await expect.poll(() => requests.length).toBe(2);
  expect(requests[0]).toMatchObject({ submit, unit_price: "1.123456", project_id: 12, idempotency_key: expect.any(String) });
  expect(requests[1].idempotency_key).toBe(requests[0].idempotency_key);
  await expect(page).toHaveURL(/\/quotations\/12$/);
  const summary = page.getByRole("region", { name: "报价概况" });
  await expect(summary.getByText("第 1 轮 · V1", { exact: true })).toBeVisible();
  await expect(summary.getByText("1.123456", { exact: true })).toBeVisible();
  await expect(summary.getByText(submit ? "1 次" : "0 次", { exact: true })).toBeVisible();
  if (!submit) await expect(page.getByLabel("单价", { exact: true })).toHaveValue("1.123456");
  expect(errors).toEqual([]);
});
