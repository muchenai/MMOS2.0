import { expect, test, type Page } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";

const base = "/api/v1/integrations/feishu";
const config = { id: 1, version: 2, company_id: 1, company_name: "合成公司", tenant_key: "synthetic", authority_mode: "ERP", read_enabled: true, can_request_preview: false, can_manage_mapping: false, can_confirm_import: false, can_provision_accounts: false };
const batch = { id: 9, status: "READING", version: 3, schema_version: 2, config_id: 1, config_version: 2, mode: "DIFF", error_code: "", created_at: "2026-11-10T04:00:00Z", preview_digest: "a".repeat(64), read_only: true, restricted: false, summary: {}, departments: [], items: [] };
const item = { id: 1, batch_id: 9, entity_kind: "PERSON", target_id: null, target_name: "合成同步人员", employee_no: "SYNTH001", classification: "UNCHANGED", decision: "KEEP", status: "READY", version: 1, error_code: "", before_values: {}, proposed_values: {} };

async function fixture(page: Page, options: { initialStatus?: string; denied?: boolean } = {}) {
  const guard = await pearlBlueApi(page);
  let details = 0, items = 0;
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/**", async route => {
    if (route.request().method() !== "GET") return route.fallback();
    const path = new URL(route.request().url()).pathname;
    if (path === `${base}/configs`) return route.fulfill({ json: [config] });
    if (path === `${base}/directory/batches`) return route.fulfill({ json: [{ ...batch, status: options.initialStatus ?? "READING" }] });
    if (path === `${base}/directory/batches/9/items`) { items++; return route.fulfill({ json: { items: [item], total: 1 } }); }
    if (path === `${base}/directory/batches/9`) {
      details++;
      if (details === 1) return route.fulfill({ json: { ...batch, status: options.initialStatus ?? "READING" } });
      await pending;
      return route.fulfill({ status: options.denied ? 403 : 200, json: options.denied ? { detail: "synthetic denial" } : { ...batch, status: "PREVIEW", version: 4 } });
    }
    return route.fallback();
  });
  return { guard, release, counts: () => ({ details, items }) };
}

for (const width of [1440, 390]) {
  test(`directory polling keeps content and input stable then stops at preview at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const f = await fixture(page);
    await page.goto("/directory-sync");
    await page.getByRole("button", { name: "同步记录" }).click();
    await page.getByRole("button", { name: "继续处理" }).click();
    const flow = page.getByRole("region", { name: "同步流程" });
    await expect(flow.getByText("合成同步人员", { exact: true })).toBeVisible();
    const search = flow.getByRole("searchbox", { name: "搜索目录明细" });
    await search.fill("未提交的搜索");
    await expect.poll(() => f.counts().details).toBe(2);
    await expect(flow.getByText("合成同步人员", { exact: true })).toBeVisible();
    await expect(search).toHaveValue("未提交的搜索");
    await page.waitForTimeout(2600);
    expect(f.counts()).toEqual({ details: 2, items: 1 });
    f.release();
    await expect.poll(() => f.counts().items).toBe(2);
    await expect(search).toHaveValue("未提交的搜索");
    await page.waitForTimeout(2600);
    expect(f.counts()).toEqual({ details: 2, items: 2 });
    expect(f.guard.unexpected).toEqual([]);
    expect(f.guard.errors).toEqual([]);
  });
}

test("an already previewed batch does not poll repeatedly", async ({ page }) => {
  const f = await fixture(page, { initialStatus: "PREVIEW" });
  await page.goto("/directory-sync");
  await page.getByRole("button", { name: "同步记录" }).click();
  await page.getByRole("button", { name: "继续处理" }).click();
  await expect(page.getByRole("region", { name: "同步流程" }).getByText("合成同步人员", { exact: true })).toBeVisible();
  await page.waitForTimeout(4500);
  expect(f.counts()).toEqual({ details: 1, items: 1 });
  expect(f.guard.unexpected).toEqual([]);
  expect(f.guard.errors).toEqual([]);
});

test("permission denial during polling clears details and stops requests", async ({ page }) => {
  const f = await fixture(page, { denied: true });
  await page.goto("/directory-sync");
  await page.getByRole("button", { name: "同步记录" }).click();
  await page.getByRole("button", { name: "继续处理" }).click();
  await expect(page.getByRole("region", { name: "同步流程" }).getByText("合成同步人员", { exact: true })).toBeVisible();
  await expect.poll(() => f.counts().details).toBe(2);
  f.release();
  await expect(page.getByRole("region", { name: "同步流程" })).toHaveCount(0);
  await expect(page.getByText("合成同步人员", { exact: true })).toHaveCount(0);
  await page.waitForTimeout(2600);
  expect(f.counts()).toEqual({ details: 2, items: 1 });
  expect(f.guard.unexpected).toEqual([]);
  expect(f.guard.errors).toEqual([]);
});
