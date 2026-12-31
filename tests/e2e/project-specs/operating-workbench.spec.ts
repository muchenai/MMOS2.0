import { expect, test, type Page } from "@playwright/test";
import { fullFinanceAccess } from "../../../apps/web-admin/src/test/financeFixtures";

const base = "/api/v1/annotation-projects/";
const projects = Array.from({ length: 12 }, (_, index) => ({ id: index + 1, name: `合成项目${index + 1}`, code: `TEST-${index + 1}`, pm_id: index < 6 ? 1 : 2, pm_name: index < 6 ? "合成甲经理" : "合成乙经理", can_submit: true }));
const metric = (value: string | null) => ({ value, complete: true, issues: [], confirmed: true });
const totals = { value: metric("1000.00"), cost: metric("600.00"), profit: metric("400.00"), margin: metric("0.4") };
const range = { start: "2026-10-23", end: "2026-10-29" };
function trendResult(selected: string | null) {
  const ids = selected === null ? projects.map(project => project.id) : selected.split(",").filter(Boolean).map(Number);
  return { project_ids: ids, points: ids.length ? [{ ...range, value: "1000.00", cost: "600.00", profit: "400.00", complete: true, metrics: totals }] : [] };
}

function comparisonResult(params: URLSearchParams, modeKey = "mode", selectedKey = "selected_project_ids") {
  const mode = params.get(modeKey) ?? "default";
  const scope = params.get("project_ids")?.split(",").map(Number);
  const pm = params.get("pm_id");
  const selected = params.get(selectedKey)?.split(",").map(Number) ?? [];
  const items = projects.filter(project => (!scope || scope.includes(project.id)) && (!pm || Number(pm) === project.pm_id))
    .filter(project => mode === "custom" ? selected.includes(project.id) : project.id <= 2)
    .filter(project => mode === "positive" ? project.id === 1 : mode === "negative" ? project.id === 2 : true)
    .map(project => {
      const negative = project.id === 2;
      return { project_id: project.id, project_name: project.name, value: "1000.00", cost: negative ? "1100.00" : "600.00", profit: negative ? "-100.00" : "400.00", margin: negative ? "-0.1" : "0.4", metrics: negative ? { ...totals, cost: metric("1100.00"), profit: metric("-100.00"), margin: metric("-0.1") } : totals };
    });
  return { mode, project_ids: items.map(row => row.project_id), items };
}
const report = { id: 11, project_id: 1, project_name: "合成项目1", project_code: "TEST-1", pm_id: 1, pm_name: "合成甲经理", week_start: range.start, week_end: range.end, first_submitted_at: "2026-10-26T08:00:00Z", updated_at: "2026-10-26T08:00:00Z", version: 1, comment_version: 0, checked_quantity: "10", subsidy: "0", extra_cost: "0", deviation: "无偏差", measures: "持续核对", plan_quantity: null, staffing_plan: "", remarks: "", pmo_comment: "", can_edit: true, can_comment: false, confirmation_status: "CONFIRMED", calculation_status: "SUCCEEDED", computed_at: "2026-10-26T08:00:00Z", input_version: 1, calculated_version: 1, baseline_version: "MMOS1.0-WEEKLY-20261023-V1", automatic_quantity: "10", output_value: "1000.00", total_cost: "600.00", profit: "400.00", profit_margin: "0.4", quantity_unit: "件", reference_unit: "件", issues: [], audit: [], metrics: [], lookups: { unit_price: "106" }, financial_summary: { available: true, reason: "", basis: "PROJECT_CUMULATIVE", accepted_amount: "1000.00", invoiced_amount: "800.00", received_amount: "600.00", outstanding_amount: "200.00", unallocated_amount: "0.00", invoice_status: "PARTIAL", receipt_status: "PARTIAL" } };
const cashEntry = { field_access: fullFinanceAccess("cash"), id: 1, version: 1, source_kind: "MANUAL", business_date: "2026-10-01", payer: "合成付款人", summary: "合成现金支出", income: "0.00", expense: "200.00", is_opening: false, remarks: "仅用于浏览器测试", status: "ACTIVE", allocations: [{ id: "00000000-0000-4000-8000-000000000001", category: "合成服务", object_key: "test/service/1", amount: "100.00" }], created_at: "2026-10-01T00:00:00Z", updated_at: "2026-10-01T00:00:00Z", allocation_status: "partial", selected_category_amount: null, allocated_amount: "100.00", unallocated_amount: "100.00", balance: null, balance_status: "OPENING_UNCONFIRMED", history: [] };

async function fixture(page: Page, finance = false, dataHints = false, summaryOverride?: Record<string, unknown>) {
  const writes: { path: string; body: Record<string, unknown> }[] = [];
  const reads: URL[] = [];
  const forbidden: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/**", async route => {
    const request = route.request(); const url = new URL(request.url()); const path = url.pathname;
    if (!path.startsWith("/api/")) return route.continue();
    const respond = (data: unknown) => route.fulfill({ status: 200, json: data });
    if (request.method() !== "GET") {
      const body = request.postDataJSON() as Record<string, unknown>;
      writes.push({ path, body });
      if (path === `${base}operations/reports`) return respond({ ...report, ...body });
      if (path === `${base}cash-journal`) return respond({ ...cashEntry, ...body });
      if (path.includes("cash-journal/")) return respond({ ...cashEntry, ...body, version: 2 });
    }
    reads.push(url);
    if (path === `${base}operations/capabilities`) return respond({ finance_access: finance, finance_fields: finance ? { cash: fullFinanceAccess("cash"), cash_overview: fullFinanceAccess("cash_overview") } : {}, can_view: true, can_submit: !finance, can_comment: !finance, is_finance: finance, can_manage_sources: !finance, can_view_cash: finance, can_manage_cash: finance, can_supervise: !finance, scope: "all", current_week_start: range.start, current_week_end: range.end });
    if (path === `${base}operations/projects`) return respond({ items: projects, total: projects.length });
    if (path === `${base}operations/issues`) return respond({ items: [], count: 0 });
    if (path === `${base}operations/trend`) return respond(trendResult(url.searchParams.get("project_ids")));
    if (path === `${base}operations/comparison`) return respond(comparisonResult(url.searchParams));
    if (path === `${base}operations/dashboard/read`) {
      const visibleTotals = dataHints ? { ...totals, cost: { ...metric(null), complete: false, missing_project_count: 1, subtotal: null }, profit: { ...metric(null), complete: false, missing_project_count: 1, subtotal: "400.00" } } : totals;
      const summary = { period: range, totals: visibleTotals, quick: { day: totals, week: visibleTotals, month: visibleTotals }, project_count: 12, issues: [], computed_at: "2026-10-26T08:00:00Z", source_issue_project_count: dataHints ? 23 : 0, unconfirmed_project_count: dataHints ? 1 : 0, unconfirmed_week_count: dataHints ? 2 : 0, incomplete_project_count: dataHints ? 1 : 0 };
      const periods = { periods: { query_range: range, current_range: range, previous_range: { start: "2026-10-16", end: "2026-10-22" }, comparison_status: "ready", is_fallback: false, through_yesterday: true }, current: totals, previous: totals, metrics: Object.fromEntries(["value", "cost", "profit"].map(key => [key, { status: "available", label: "持平", percent: "0", color: "neutral", reasons: [] }])) };
      const trend = url.searchParams.get("include_trend") === "false" ? null : trendResult(url.searchParams.get("trend_project_ids"));
      return respond({ summary: { ...summary, ...summaryOverride }, periods, trend, comparison: comparisonResult(url.searchParams), margin_comparison: comparisonResult(url.searchParams, "margin_mode", "margin_selected_project_ids") });
    }
    if (path === `${base}operations/explanations`) return respond({ period: range, total: 0, items: [], matching_project_count: 0, checked_at: "2026-11-04T00:00:00Z" });
    if (path === `${base}operations/reports`) return respond({ items: [{ ...report, can_edit: !finance }], total: 1 });
    if (path === `${base}operations/unsubmitted`) return respond({ items: [], total: 0 });
    if (path === `${base}operations/projects/1/weeks/${range.start}`) return respond({
      ...report, id: null, first_submitted_at: null, confirmation_status: "UNSUBMITTED",
      calculation_status: "PREVIEW", can_create: !finance, checked_quantity: null,
      quantity_unit: "小时", reference_unit: "小时", lookups: { pricing_method: "包天" },
    });
    if (path === `${base}operations/reports/11`) return respond({ ...report, can_edit: !finance });
    if (path === `${base}cash-overview`) return respond({ field_access: fullFinanceAccess("cash_overview"), income: "1000.00", expense: "200.00", net: "800.00", count: 2, coverage: "recorded", trend: [{ period: "2026-10-01", income: "1000.00", expense: "200.00", net: "800.00" }], composition: [{ category: "合成服务", amount: "100.00" }, { category: "未关联支出", amount: "100.00" }], payers: [{ payer: "合成付款人", label: "合成付款人", amount: "1000.00" }], exclusions: [], computed_at: "2026-10-26T08:00:00Z", source_note: "独立浏览器测试数据，不自动导入旧回款记录" });
    if (path === `${base}cash-journal`) return respond({ items: [cashEntry], total: 1 });
    if (path === `${base}cash-journal/summary`) return respond({ pending_review_count: 0, unallocated_income_amount: "0.00", unallocated_expense_amount: "100.00" });
    if (path === `${base}cash-journal/targets`) return respond({ items: [{ id: 21, kind: "RECEIVABLE", label: "合成发票 · 合成验收", project_name: "合成项目1", invoice_id: 10, invoice_no: "TEST-INV", currency: "CNY", available_amount: "300.00", approval_type: "" }], total: 1 });
    if (path === `${base}cash-journal/1`) return respond(cashEntry);
    if (path === `${base}bank-account-options`) return respond({ items: [], count: 0, account_mode_active: false, field_access: fullFinanceAccess("bank") });
    forbidden.push(`${request.method()} ${path}`);
    return route.fulfill({ status: 500, json: { detail: "Unmocked request blocked in isolated UI test" } });
  });
  return { writes, reads, forbidden, errors };
}

test("compact data hints support hover, keyboard, scoped details and narrow screens", async ({ page }, info) => {
  const state = await fixture(page, false, true);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/test/browser/operating-workbench.html?pm=1&project=1");
  const hints = page.getByRole("group", { name: "数据提示" });
  const source = hints.getByRole("button", { name: "来源待核对 23 个项目" });
  await expect(source).toBeVisible();
  await expect(page.locator('.operating-dashboard > .ant-alert')).toHaveCount(0);
  await expect(page.locator('.operating-kpi--cost .operating-amount')).toHaveText('—');
  await expect(page.getByRole('button', { name: '理论成本待核对', exact: true })).toHaveText('待核对');
  await expect(page.getByRole('button', { name: '利润待核对', exact: true })).toHaveText('可计算小计');
  await page.screenshot({ path: info.outputPath('compact-hints-desktop.png'), fullPage: true });
  await source.hover();
  const explanation = page.getByRole('dialog', { name: '来源待核对', exact: true });
  await expect(explanation).toBeVisible();
  await explanation.getByRole('button', { name: '查看来源异常' }).hover();
  await expect(explanation).toBeVisible();
  expect(state.reads.filter(url => url.pathname.endsWith('/explanations'))).toHaveLength(0);
  await page.mouse.move(0, 0);
  await expect(explanation).toBeHidden();
  await source.focus();
  await source.press('Enter');
  await expect(explanation).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(explanation).toBeHidden();
  await expect(source).toBeFocused();
  await source.press('Space');
  await expect(explanation).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(explanation.getByRole('button', { name: '查看来源异常' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('dialog', { name: /^项目数据核对/ })).toBeVisible();
  expect(state.reads.filter(url => url.pathname.endsWith('/explanations')).at(-1)?.searchParams.get('category')).toBe('source');
  expect(state.reads.filter(url => url.pathname.endsWith('/explanations')).at(-1)?.searchParams.get('project_ids')).toBe('1');
  expect(state.reads.filter(url => url.pathname.endsWith('/explanations')).at(-1)?.searchParams.get('pm_id')).toBe('1');
  await page.getByRole('dialog', { name: /^项目数据核对/ }).getByRole('button', { name: '关闭', exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: info.outputPath('compact-hints-mobile.png'), fullPage: true });
  await hints.getByRole('button', { name: '周报未提交 1 个项目' }).click();
  const mobileHint = page.getByRole('dialog', { name: '周报未提交', exact: true });
  await expect(mobileHint).toContainText('涉及 2 个业务周');
  const rect = await mobileHint.boundingBox();
  expect(rect!.x).toBeGreaterThanOrEqual(0);
  expect(rect!.x + rect!.width).toBeLessThanOrEqual(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await mobileHint.getByRole('button', { name: '查看未提交明细' }).click();
  await expect(page.getByRole('dialog', { name: /周报待确认/ })).toBeVisible();
  expect(state.reads.filter(url => url.pathname.endsWith('/explanations')).at(-1)?.searchParams.get('category')).toBe('unconfirmed');
  expect(state.forbidden).toEqual([]);
  expect(state.errors).toEqual([]);
});

test("period manager and group filters survive the drilldown into weekly totals", async ({ page }) => {
  const state = await fixture(page);
  const members = projects.slice(0, 2).map(project => ({ ...project, group_id: 1, managers: [{ id: 99, name: '期间负责人' }] }));
  await page.route('**/operations/projects?**', route => route.fulfill({ json: { items: members, total: members.length } }));
  const weeklyQueries: URLSearchParams[] = [];
  await page.route('**/operations/reports/weekly-groups?**', route => {
    weeklyQueries.push(new URL(route.request().url()).searchParams);
    return route.fulfill({ json: { total: 1, items: [{ week_start: range.start, week_end: range.end, totals, groups: [] }] } });
  });
  await page.goto('/test/browser/operating-workbench.html?tab=dashboard&group=1');
  await page.getByRole('combobox', { name: '经营项目经理' }).click();
  await page.locator('.ant-select-dropdown:visible').getByText('期间负责人', { exact: true }).click();
  await expect.poll(() => state.reads.findLast(url => url.pathname.endsWith('/dashboard/read'))?.searchParams.get('pm_id')).toBe('99');
  await page.getByRole('button', { name: /^环比：/ }).first().click();
  await page.getByRole('button', { name: '查看本期周报' }).click();
  await expect(page.getByRole('tab', { name: '详细周报' })).toHaveAttribute('aria-selected', 'true');
  await expect.poll(() => Object.fromEntries(weeklyQueries.at(-1) ?? [])).toMatchObject({ ...range, pm_id: '99', group_ids: '1' });
  expect(state.errors).toEqual([]);
});

test("comparison drilldown and browser back preserve the dashboard filter scope", async ({ page }, info) => {
  const state = await fixture(page);
  await page.goto("/test/browser/operating-workbench.html");
  await expect(page.getByText("合计产值（元）", { exact: true })).toBeVisible();
  await expect(page.getByText(/个项目 · 最近计算/)).toHaveCount(0);
  expect(state.reads.filter(url => /\/(summary|trend|comparison|comparison-periods)$/.test(url.pathname))).toHaveLength(0);
  expect(state.reads.filter(url => url.pathname.endsWith("/dashboard/read"))).toHaveLength(1);
  await page.getByRole("radiogroup", { name: "趋势粒度" }).getByText("周", { exact: true }).click();
  await expect.poll(() => state.reads.filter(url => url.pathname.endsWith("/trend")).map(url => url.searchParams.get("granularity"))).toEqual(["week"]);
  await page.getByRole("radiogroup", { name: "项目金额对比模式" }).getByText("仅负值", { exact: true }).click();
  await expect.poll(() => state.reads.filter(url => url.pathname.endsWith("/comparison")).map(url => url.searchParams.get("mode"))).toEqual(["negative"]);
  expect(state.reads.filter(url => url.pathname.endsWith("/dashboard/read"))).toHaveLength(1);
  await page.getByRole("combobox", { name: "经营统计周期", exact: true }).click();
  await page.locator(".ant-select-dropdown:visible").getByText("当月", { exact: true }).click();
  await expect.poll(() => {
    const params = state.reads.filter(url => url.pathname.endsWith("/dashboard/read")).at(-1)?.searchParams;
    return [params?.get("kind"), params?.get("granularity"), params?.get("mode"), params?.get("margin_mode")];
  }).toEqual(["month", "week", "negative", "default"]);
  await page.getByRole("combobox", { name: "经营项目经理", exact: true }).click();
  await page.locator(".ant-select-dropdown:visible").getByText("合成甲经理", { exact: true }).click();
  await page.getByRole("combobox", { name: "经营项目", exact: true }).click();
  await page.locator(".ant-select-dropdown:visible").getByText("TEST-1 · 合成项目1", { exact: true }).click();
  await expect.poll(() => new URL(page.url()).searchParams.get("project")).toBe("1");
  const dashboardUrl = page.url();
  await page.getByRole("button", { name: /^环比：/ }).first().click();
  await page.getByRole("button", { name: "查看上期周报", exact: true }).click();
  await expect(page.getByRole("tab", { name: /详细周报/ })).toHaveAttribute("aria-selected", "true");
  await expect.poll(() => new URL(page.url()).searchParams.get("start")).toBe("2026-10-16");
  await expect(page.getByRole("button", { name: "详情", exact: true })).toBeVisible();
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath(`weekly-list-${width}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goBack();
  await expect(page).toHaveURL(dashboardUrl);
  await expect(page.getByRole("tab", { name: "经营看板", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect.poll(() => state.reads.filter(url => url.pathname.endsWith("/dashboard/read")).at(-1)?.searchParams.get("kind")).toBe("month");
  expect(new URL(page.url()).searchParams.get("pm")).toBe("1");
  expect(new URL(page.url()).searchParams.get("project")).toBe("1");
  expect(state.forbidden).toEqual([]);
  expect(state.errors).toEqual([]);
});

test("the workbench finance home tab keeps the cash components and net drilldown and opens the journal", async ({ page }, info) => {
  const state = await fixture(page, true);
  await page.goto("/test/browser/operating-workbench.html?finance_home=1");
  await expect(page.getByRole("tab", { name: "经营看板", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tab", { name: "财务概览", exact: true })).toHaveCount(0);
  const harnessPath = new URL(page.url()).pathname;
  await page.locator(".operating-primary-tabs > .ant-tabs-nav").getByRole("tab", { name: "财务首页", exact: true }).click();
  const home = page.getByRole("region", { name: "财务首页", exact: true });
  await expect(home).toBeVisible();
  // The finance home is a workbench tab now: only the tab query changes, and the page carries no title bar or refresh button.
  expect(new URL(page.url()).pathname).toBe(harnessPath);
  await expect.poll(() => new URL(page.url()).searchParams.get("tab")).toBe("finance");
  await expect(home.getByRole("heading", { name: "财务首页", exact: true })).toHaveCount(0);
  await expect(home.getByRole("button", { name: /^刷\s*新$/ })).toHaveCount(0);
  await expect(home.getByRole("button", { name: "本月净收支 800.00元", exact: true })).toBeVisible();
  await expect(home.getByText("收入 1,000.00 元 / 支出 200.00 元", { exact: true })).toBeVisible();
  await expect(home.getByLabel("未关联支出", { exact: true })).toContainText("100.00");
  await expect.poll(() => state.reads.some(url => url.pathname.endsWith("cash-overview") && url.searchParams.get("grain") === "day" && /-01$/.test(url.searchParams.get("date_from") ?? ""))).toBe(true);
  await expect(page.getByRole("button", { name: /收支净额/ })).toContainText("800.00");
  await page.getByRole("button", { name: /收支净额/ }).click();
  await expect(page.getByRole("dialog", { name: "收支净额明细" })).toBeVisible();
  await expect.poll(() => state.reads.some(url => url.pathname.endsWith("cash-journal") && url.searchParams.get("direction") === "net")).toBe(true);
  await page.getByRole("dialog", { name: "收支净额明细" }).getByRole("button", { name: "关闭", exact: true }).click();
  for (const width of [1920, 1280, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(page.getByRole("button", { name: /收支净额/ })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath(`cash-${width}.png`), fullPage: true });
  }
  // Entry registration itself is covered by finance-cash.spec.ts; here the home only has to open the journal.
  await page.getByRole("button", { name: "维护日记账", exact: true }).click();
  await expect(page.getByRole("region", { name: "现金日记账", exact: true })).toBeVisible();
  expect(new URL(page.url()).pathname).toBe("/workbench/cash");
  expect(state.writes).toEqual([]);
  expect(state.forbidden).toEqual([]); expect(state.errors).toEqual([]);
});

test("operating roles retain independent chart selections and create a versioned weekly supplement", async ({ page }, info) => {
  const state = await fixture(page);
  await page.goto("/test/browser/operating-workbench.html");
  await expect(page.getByRole("tab", { name: "财务概览", exact: true })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "财务首页", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "配置趋势项目", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "合成项目1", exact: true }).first()).toBeVisible();
  await page.screenshot({ path: info.outputPath("operating-dashboard-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("operating-dashboard-mobile.png"), fullPage: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.getByRole("button", { name: "配置趋势项目", exact: true }).click();
  const trend = page.getByRole("dialog");
  await trend.getByRole("button", { name: /清\s*空/ }).click();
  await trend.getByRole("checkbox", { name: "合成项目1 · 合成甲经理 · TEST-1", exact: true }).check();
  await trend.getByRole("button", { name: /应\s*用/ }).click();
  await expect.poll(() => state.reads.some(url => url.pathname.endsWith("/trend") && url.searchParams.get("project_ids") === "1")).toBe(true);
  await page.getByRole("button", { name: "配置项目", exact: true }).first().click();
  const picker = page.getByRole("dialog");
  await picker.getByRole("button", { name: "全选当前候选", exact: true }).click();
  await expect(picker.getByRole("button", { name: /应\s*用/ })).toBeDisabled();
  await expect(picker.getByRole("alert")).toContainText("最多选择 10 个项目");
  await picker.getByRole("button", { name: /取\s*消/ }).click();
  await page.getByRole("combobox", { name: "经营项目经理", exact: true }).click();
  await page.locator(".ant-select-dropdown:visible").getByText("合成乙经理", { exact: true }).click();
  await expect.poll(() => state.reads.filter(url => url.pathname.endsWith("/dashboard/read")).at(-1)?.searchParams.get("include_trend")).toBe("false");
  await expect(page.getByText("独立项目范围：1 个项目；仅与顶部共用日期。")).toBeVisible();
  await page.getByRole("combobox", { name: "经营项目经理", exact: true }).click();
  await page.locator(".ant-select-dropdown:visible").getByText("合成甲经理", { exact: true }).click();
  await page.getByRole("combobox", { name: "经营项目", exact: true }).click();
  await page.locator(".ant-select-dropdown:visible").getByText("TEST-1 · 合成项目1", { exact: true }).click();
  await page.getByRole("button", { name: "填写本周周报", exact: true }).click();
  const form = page.getByRole("dialog");
  await expect(form.locator(".ant-input-suffix")).toHaveText("小时");
  for (const [label, value] of [["核对有效量（选填）", "10.25"], ["项目补贴（元）", "0"], ["额外成本（元）", "0"], ["关键偏差", "无偏差"], ["应对措施", "持续核对"]]) await form.getByLabel(label, { exact: true }).fill(value);
  await form.getByRole("button", { name: "提交周报", exact: true }).click();
  await expect(page.getByRole("heading", { name: "合成项目1", exact: true })).toBeVisible();
  expect(state.writes.find(row => row.path.endsWith("operations/reports"))?.body).toMatchObject({ project_id: 1, week_start: range.start, checked_quantity: "10.25", subsidy: "0", extra_cost: "0" });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("weekly-detail-mobile.png"), fullPage: true });
  expect(state.forbidden).toEqual([]); expect(state.errors).toEqual([]);
});


test("workbench uses one navigation row and preserves business filters across tabs", async ({ page }, info) => {
  const state = await fixture(page, true);
  await page.goto("/test/browser/operating-workbench.html?finance_home=1&tab=dashboard&project=1&pm=1&kind=month&date=2026-10-28");
  const navigation = page.locator(".operating-primary-tabs > .ant-tabs-nav");
  // The finance home tab leads the row, yet an explicit dashboard link still lands on the dashboard.
  await expect(navigation.getByRole("tab")).toHaveText([/^财务首页$/, /^经营看板$/, /详细周报/]);
  await expect(navigation.getByRole("tab", { name: "财务首页", exact: true })).toHaveAttribute("aria-selected", "false");
  await expect(page.getByRole("tab", { name: "经营看板", exact: true })).toHaveCount(1);
  await expect(navigation.getByRole("tab", { name: "经营看板", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText("合计产值（元）", { exact: true })).toBeVisible();
  await navigation.getByRole("tab", { name: /详细周报/ }).click();
  await expect(page.getByRole("button", { name: "详情", exact: true })).toBeVisible();
  await expect.poll(() => new URL(page.url()).searchParams.get("tab")).toBe("reports");
  await navigation.getByRole("tab", { name: "经营看板", exact: true }).click();
  expect(new URL(page.url()).searchParams.get("project")).toBe("1");
  expect(new URL(page.url()).searchParams.get("pm")).toBe("1");
  expect(new URL(page.url()).searchParams.get("kind")).toBe("month");
  await page.screenshot({ path: info.outputPath("unified-workbench-navigation.png"), fullPage: true });
  expect(state.forbidden).toEqual([]); expect(state.errors).toEqual([]);
});


test("dashboard shows known amounts and counts without turning partial ratios into complete results", async ({ page }) => {
  const partial = { value: null, subtotal: '100.00', complete: false, confirmed: true, issues: ['missing:approved_quote'], missing_project_count: 1 };
  const metrics = { value: partial, cost: { ...partial, subtotal: '40.00' }, profit: { ...partial, subtotal: '60.00' }, margin: { ...partial, subtotal: null } };
  const state = await fixture(page, false, false, { totals: metrics, quick: { day: metrics, week: metrics, month: metrics }, project_count: 2, incomplete_project_count: 1, issues: ['missing:approved_quote'], computed_at: null });
  await page.goto('/test/browser/operating-workbench.html');
  const valueCard = page.locator('.operating-kpi--value');
  await expect(valueCard).toContainText('100.00');
  await expect(valueCard).toContainText('可计算小计');
  await valueCard.getByRole('button', { name: '产值待核对' }).click();
  await expect(page.getByRole('dialog', { name: '产值待核对' })).toContainText('1 个项目待核对');
  await page.keyboard.press('Escape');
  await expect(page.getByText('已纳入统计：2 个项目')).toBeVisible();
  await page.getByRole('button', { name: '数据不完整 1 个项目' }).click();
  await expect(page.getByRole('dialog', { name: '数据不完整' })).toContainText('部分指标仅展示可计算小计');
  await expect(page.getByRole('table', { name: '当日当周当月经营概览' })).toContainText('100.00');
  expect(state.errors).toEqual([]);
});
