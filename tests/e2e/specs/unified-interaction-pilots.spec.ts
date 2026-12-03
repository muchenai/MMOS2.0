import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";
import { quotationFixture } from "../../../apps/web-admin/src/test/quotationFixture";

const name = "合成报价项目-跨区域多语种采集与数据评估-".repeat(12);
const base = "/api/v1/annotation-projects/";

for (const width of [1440, 390]) {
  test(`quotation return keeps filters and pagination at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await pearlBlueApi(page);
    const reads: URL[] = [];
    const quote = { ...quotationFixture, project_name: name, project_code: "SYNTH-Q012",
      stage: "SUCCEEDED", status: "SUCCEEDED", project_status: "OPERATING",
      capabilities: { ...quotationFixture.capabilities, can_review: false } };
    const responses: Record<string, unknown> = {
      [`${base}capabilities`]: { ...legacyCapabilities, permissions_mode: "GRANULAR", can_view_projects: true,
        operations: { "annotation.view_project": true, "annotation.view_quotation": true } },
      [`${base}quotations`]: { count: 41, summary: { SUCCEEDED: 41 }, items: [quote] },
      [`${base}projects/12`]: { ...projectFixture, project_id: 12, project_name: name, status: "OPERATING",
        can_view_history: false, can_view_trial: false },
      [`${base}projects/12/quotation-context`]: {
        flow_revision: 1, project_id: 12, commercial_workflow_version: 2, requires_signing_confirmation: false,
        eligible: true, blocked_reason: "", source: { ...quotationFixture.source, project_name: name, project_code: "SYNTH-Q012" },
        latest_quote: quote, history: [], pricing_methods: ["包时", "包天", "包月", "计件"],
        capabilities: { ...quotationFixture.capabilities, can_review: false },
      },
    };
    await page.route("**/api/**", route => {
      const url = new URL(route.request().url());
      if (url.pathname === `${base}quotations`) reads.push(url);
      return route.request().method() === "GET" && url.pathname in responses
        ? route.fulfill({ json: responses[url.pathname] }) : route.fallback();
    });
    await page.goto("/quotations");
    await page.getByRole("tab", { name: "报价结果", exact: true }).click();
    const search = page.getByRole("searchbox", { name: "搜索报价项目" });
    await search.fill("私有搜索不进地址栏");
    await search.press("Enter");
    await page.locator(".ant-pagination-item-2").click();
    await expect.poll(() => reads.at(-1)?.searchParams.get("offset")).toBe("20");
    const row = page.getByRole("row").filter({ hasText: "SYNTH-Q012" });
    const title = row.locator(".commercial-project-text strong");
    expect(await title.evaluate(el => el.getBoundingClientRect().right <= el.closest("td")!.getBoundingClientRect().right)).toBe(true);
    await row.locator(".commercial-project-link").hover();
    await expect(page.getByRole("tooltip")).toContainText(name);
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await row.getByRole("button", { name: "复制项目名称" }).click();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(name);
    await expect(page.getByRole("region", { name: "项目全名" })).toHaveCount(0);
    await row.focus();
    await row.press("Enter");
    await expect(page).toHaveURL(/\/quotations\/12$/);
    await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
    await page.getByRole("button", { name: "返回列表" }).click();
    await expect(search).toHaveValue("私有搜索不进地址栏");
    await expect(page.getByRole("tab", { name: "报价结果", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(page.locator(".ant-pagination-item-2")).toHaveClass(/ant-pagination-item-active/);
    expect(reads.at(-1)?.searchParams.get("stage")).toBe("SUCCEEDED");
    expect(reads.at(-1)?.searchParams.get("offset")).toBe("20");
    expect(page.url()).not.toContain("搜索");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
    await page.screenshot({ path: test.info().outputPath(`quotation-return-${width}.png`), fullPage: true });
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}
