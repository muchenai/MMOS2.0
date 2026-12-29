import { randomUUID } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import type { components } from "../../../packages/api-client/src/generated/schema";

type Schema = components["schemas"];
type Change = Schema["AttendanceMonthChangeOut"];
type Facts = Schema["AttendanceMonthEffectivePage"];
const api = "/api/v1/annotation-projects/attendance";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
const database = process.env.POSTGRES_DB ?? "";
const sessions = resolve(process.env.PROJECT_E2E_FIXTURES!);
const directory = dirname(sessions);
type Role = "pm1" | "output_pa" | "attendance_hr";
let identities: Record<Role, { person_id: number; user_id: number; storage: NonNullable<Parameters<Browser["newContext"]>[0]>["storageState"] }>;
let fixture: {
  project: { id: number; name: string }; department: { id: number; name: string };
  member: { id: number; name: string }; pm_name: string; table_url: string;
};
let pmId: number;
function loadOwnedFixture() {
  // Collection (--list) must not need live sessions or open private fixture files.
  if (!/^erp_e2e_[0-9a-f]{32}$/.test(database) || basename(directory) !== database || basename(sessions) !== "sessions.json")
    throw new Error("Use the isolated project E2E runner");
  const owner = JSON.parse(readFileSync(join(directory, "owner.json"), "utf8"));
  if (owner.database !== database || owner.runner_pid !== Number(process.env.PROJECT_E2E_RUNNER_PID))
    throw new Error("Attendance requires the exact runner-owned fixture");
  const data = JSON.parse(readFileSync(sessions, "utf8"));
  identities = data;
  fixture = data.attendance_month;
  pmId = identities.pm1.person_id;
}
const clock = join(directory, "attendance-clock.json");
const protocol = join(directory, "attendance-protocol.json");
function freeze(now: string) { writeFileSync(clock, JSON.stringify({ now }), "utf8"); }

test.use({ actionTimeout: 15_000, trace: "off", video: "off", screenshot: "off" });
test.describe.configure({ timeout: 150_000 });

async function session(browser: Browser, role: Role) {
  const context = await browser.newContext({ baseURL: origin, storageState: identities[role].storage, serviceWorkers: "block" });
  await context.route("**/*", (route) => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  const response = await context.request.get("/api/v1/iam/session");
  expect(response.status()).toBe(200);
  expect((await response.json()).user?.id).toBe(identities[role].user_id);
  return context;
}
async function get<T>(context: BrowserContext, path: string): Promise<T> {
  const response = await context.request.get(path);
  expect(response.status()).toBe(200);
  return response.json();
}
async function write(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find((cookie) => cookie.name === "erp_csrftoken");
  if (!csrf) throw new Error("Missing CSRF cookie on the owned session");
  return context.request.post(path, { data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
}
test.beforeAll(() => { loadOwnedFixture(); });
const facts = (context: BrowserContext, id: number) => get<Facts>(context, `${api}/months/${id}/effective`);
// Project only safe projections in failures; do not print source snapshots or session material.
const rowVersions = (page: Facts) => page.items
  .map(({ id, row_id, version }) => [id, row_id, version])
  .sort((a, b) => a[1] - b[1]);
async function action<T>(page: Page, path: string, click: () => Promise<unknown>): Promise<T> {
  const [response] = await Promise.all([
    page.waitForResponse((res) => res.request().method() === "POST" && new URL(res.url()).pathname === path), click(),
  ]);
  expect(response.status()).toBe(200);
  return response.json();
}
async function readSheet(page: Page, month: string) {
  await page.goto(`/attendance?owner=${pmId}&month=${month}`);
  await page.getByRole("button", { name: "提报出勤", exact: true }).click();
  const modal = page.getByRole("dialog", { name: "提报出勤", exact: true });
  await expect(modal.getByRole("radio", { name: "飞书表格导入", exact: true })).toBeChecked();
  await modal.getByLabel("飞书出勤表格链接", { exact: true }).fill(fixture.table_url);
  const created = await action<Change>(page, `${api}/month-changes`, () => modal.getByRole("button", { name: "读取并预览出勤表" }).click());
  await expect(page).toHaveURL((url) => url.pathname === `/attendance/month-changes/${created.id}` && url.searchParams.get("month") === month);
  await expect.poll(async () => (await get<Change>(page.context(), `${api}/month-changes/${created.id}`)).status).toBe("PREVIEW");
  return get<Change>(page.context(), `${api}/month-changes/${created.id}`);
}
async function confirm(page: Page, preview: Change) {
  await page.getByRole("button", { name: "确认覆盖", exact: true }).click();
  const pop = page.getByRole("tooltip").filter({ hasText: "覆盖本月完整出勤表？" });
  await expect(pop).toBeVisible();
  return action<Change>(page, `${api}/month-changes/${preview.id}/confirm`, () => pop.getByRole("button", { name: "确认覆盖", exact: true }).click());
}
async function review(hr: BrowserContext, change: Change, decision: "APPROVE" | "RETURN") {
  const pending = await get<Schema["TodoPage"]>(hr, "/api/v1/approvals/todos?tab=PENDING");
  const tasks = pending.items.filter((task) => task.type === "PM_MONTH_ATTENDANCE" && task.attendance_month_change_id === change.id);
  expect(tasks.map((task) => task.can_review)).toEqual([true]);
  const page = await hr.newPage();
  await page.goto(`/todos/${tasks[0].id}`);
  await expect(page.getByText("本次出勤已提交，等待人事审核", { exact: true })).toBeVisible();
  const button = page.getByRole("button", { name: decision === "APPROVE" ? "通过本次变更" : "驳回本次变更", exact: true });
  if (decision === "RETURN") {
    await button.click();
    await expect(page.getByText("请填写驳回原因", { exact: true })).toBeVisible();
  }
  await page.getByLabel("人事核对意见", { exact: true }).fill("合成月表核对意见");
  const reviewed = await action<Change>(page, `${api}/month-changes/${change.id}/review`, () => button.click());
  await expect(button).toHaveCount(0);
  expect(reviewed.status).toBe(decision === "APPROVE" ? "APPLIED" : "REJECTED");
  const again = await get<Schema["TodoPage"]>(hr, "/api/v1/approvals/todos?tab=PENDING");
  expect(again.items.some((item) => item.id === tasks[0].id)).toBe(false);
  await page.close();
}

test("PM previews a frozen mixed sheet, then HR decides one overdue full replacement", async ({ browser }) => {
  const pm = await session(browser, "pm1"), hr = await session(browser, "attendance_hr");
  const original = readFileSync(protocol, "utf8");
  const originalClock = readFileSync(clock, "utf8");
  const month = "2026-09";
  try {
    freeze("2026-10-03T23:59:59+08:00");
    const page = await pm.newPage();
    const preview = await readSheet(page, month);
    expect([preview.owner_pm_id, preview.actor_id, preview.valid_count, preview.error_count, preview.late]).toEqual([pmId, identities.pm1.user_id, 3, 0, false]);
    expect(preview.rows.map((r) => [r.target_kind, r.target_id, r.values?.attendance_days])).toEqual([
      ["PROJECT", fixture.project.id, "12"], ["DEPARTMENT", fixture.department.id, "5"], ["PROJECT", fixture.project.id, "3"],
    ]);
    expect((await facts(pm, preview.month_id)).total).toBe(0);
    // Change the synthetic upstream AFTER reading. Refreshing differences is not a new sheet read.
    const next = JSON.parse(original);
    next.sheet.revision = "43";
    next.sheet.values[3][3] = "14";
    next.sheet.values.pop();
    writeFileSync(protocol, JSON.stringify(next), "utf8");
    const refreshed = await action<Change>(page, `${api}/month-changes/${preview.id}/preview`, () => page.getByRole("button", { name: "刷新差异预览" }).click());
    expect(refreshed.version).toBeGreaterThan(preview.version);
    expect(refreshed.rows.map((r) => r.values?.attendance_days)).toEqual(["12", "5", "3"]);
    // Wait for the detail reload after refresh before confirming that version.
    await page.reload();
    const applied = await confirm(page, refreshed);
    expect(applied.status).toBe("APPLIED");
    const before = await facts(pm, applied.month_id);
    expect(before.total).toBe(3);
    expect(before.items).toHaveLength(3);
    expect(new Set(before.items.map((row) => row.row_id)).size).toBe(3);
    expect(before.items.find((r) => r.target_type === "PROJECT" && r.person_id === fixture.member.id)?.values.attendance_days).toBe("12");

    freeze("2026-10-04T00:00:00+08:00");
    const late = await readSheet(page, month);
    expect(late.month_id).toBe(applied.month_id);
    expect(late.late).toBe(true);
    expect(late.missing_records.map((r) => r.person_id)).toEqual([identities.output_pa.person_id]);
    const pending = await confirm(page, late);
    expect(pending.status).toBe("PENDING_REVIEW");
    expect(pending.rows.filter((row) => row.action === "REMOVE").length).toBe(1);
    expect(rowVersions(await facts(pm, pending.month_id))).toEqual(rowVersions(before));
    expect((await hr.request.get(`${api}/months/${pending.month_id}/effective`)).status()).toBe(403);
    await review(hr, pending, "APPROVE");
    const after = await facts(pm, pending.month_id);
    expect(after.total).toBe(2);
    expect(after.items).toHaveLength(2);
    expect(new Set(after.items.map((row) => row.row_id)).size).toBe(2);
    expect(after.items.find((r) => r.target_type === "PROJECT")?.values.attendance_days).toBe("14");
    expect(after.items.find((r) => r.target_type === "DEPARTMENT")?.values.attendance_days).toBe("5");
    expect(after.items.some((r) => r.person_id === identities.output_pa.person_id)).toBe(false);
    const history = await get<Schema["AttendanceMonthChangePage"]>(pm, `${api}/months/${pending.month_id}/changes`);
    expect(history.items.map((r) => [r.id, r.is_replaced])).toEqual([[pending.id, false], [applied.id, true]]);

    // October belongs to the PA scenario. A new PM month must leave September intact.
    freeze("2026-11-01T12:00:00+08:00");
    const november = await confirm(page, await readSheet(page, "2026-11"));
    expect(november.status).toBe("APPLIED");
    expect(november.month_id).not.toBe(applied.month_id);
    expect(rowVersions(await facts(pm, applied.month_id))).toEqual(rowVersions(after));
  } finally {
    writeFileSync(protocol, original, "utf8");
    writeFileSync(clock, originalClock, "utf8");
    await Promise.all([pm.close(), hr.close()]);
  }
});

test("PA selects the PM and manually fills only an authorized project; a late rejection retains the effective row", async ({ browser }) => {
  const pm = await session(browser, "pm1"), pa = await session(browser, "output_pa"), hr = await session(browser, "attendance_hr");
  const originalClock = readFileSync(clock, "utf8"), month = "2026-10";
  try {
    const page = await pa.newPage();
    async function manual(days: string, countBefore: number) {
      await page.goto(`/attendance?month=${month}`);
      await page.getByLabel("归属 PM", { exact: true }).click();
      await page.locator(".ant-select-dropdown:visible").getByText(fixture.pm_name, { exact: true }).click();
      await page.getByRole("button", { name: "提报出勤", exact: true }).click();
      const modal = page.getByRole("dialog", { name: "提报出勤", exact: true });
      await modal.getByRole("radio", { name: "手工填报", exact: true }).click();
      await modal.getByLabel("填补归集对象", { exact: true }).click();
      const options = page.locator(".ant-select-dropdown:visible .ant-select-item-option-content");
      await expect(options.filter({ hasText: fixture.department.name })).toHaveCount(0);
      await options.filter({ hasText: `项目 · ${fixture.project.name}` }).click();
      const record = await action<Schema["AttendanceMonthOut"]>(page, `${api}/months`, () => modal.getByRole("button", { name: "载入对象人员名单" }).click());
      await modal.getByRole("checkbox", { name: `填补 ${fixture.member.name}`, exact: true }).check();
      await modal.getByLabel(`${fixture.member.name} 员工类型`, { exact: true }).fill("线上");
      await modal.getByLabel(`${fixture.member.name} 工资天数`, { exact: true }).fill("20");
      await modal.getByLabel(`${fixture.member.name} 出勤天数`, { exact: true }).fill(days);
      await modal.getByRole("button", { name: "预览所选人员" }).click();
      await expect(modal.getByRole("heading", { name: "确认填报内容" })).toBeVisible();
      expect((await facts(pm, record.id)).total).toBe(countBefore);
      return action<Change>(page, `${api}/months/${record.id}/fill`, () => modal.getByRole("button", { name: "确认提交出勤" }).click());
    }
    freeze("2026-11-03T23:59:59+08:00");
    const applied = await manual("6", 0);
    expect([applied.kind, applied.status, applied.owner_pm_id, applied.actor_id]).toEqual(["ROSTER", "APPLIED", pmId, identities.output_pa.user_id]);
    const before = await facts(pm, applied.month_id);
    expect(before.items.map((r) => [r.target_id, r.person_id, r.values.attendance_days])).toEqual([[fixture.project.id, fixture.member.id, "6"]]);
    const denied = await write(pa, `${api}/months/${applied.month_id}/fill`, {
      target_kind: "DEPARTMENT", target_id: fixture.department.id, rows: [{ person_id: fixture.member.id, employee_type: "线上", wage_days: "20", attendance_days: "1", remarks: "合成填报" }], idempotency_key: randomUUID(),
    });
    expect(denied.status()).toBe(403);
    const deniedSheet = await write(pa, `${api}/month-changes`, { owner_pm_id: pmId, month, source_url: fixture.table_url, idempotency_key: randomUUID() });
    expect(deniedSheet.status()).toBe(403);
    freeze("2026-11-04T00:00:00+08:00");
    const pending = await manual("7", 1);
    expect(pending.status).toBe("PENDING_REVIEW");
    expect(rowVersions(await facts(pm, applied.month_id))).toEqual(rowVersions(before));
    await review(hr, pending, "RETURN");
    expect(rowVersions(await facts(pm, applied.month_id))).toEqual(rowVersions(before));
  } finally {
    writeFileSync(clock, originalClock, "utf8");
    await Promise.all([pm.close(), pa.close(), hr.close()]);
  }
});

test("PM opens monthly attendance from the project navigation", async ({ browser }) => {
  const pm = await session(browser, "pm1");
  try {
    const page = await pm.newPage();
    await page.goto("/account");
    const nav = page.getByRole("navigation", { name: "主要导航" });
    await nav.getByText("项目中心", { exact: true }).click();
    await nav.getByText("项目管理", { exact: true }).click();
    await nav.getByRole("menuitem", { name: "产出出勤", exact: true }).click();
    await page.getByRole("tab", { name: "出勤提报", exact: true }).click();
    await expect(page.getByRole("heading", { name: "PM 月度出勤", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "提报出勤", exact: true })).toBeEnabled();
  } finally { await pm.close(); }
});

test("retired project, submission and batch bookmarks open the PM month without reading legacy records", async ({ browser }) => {
  const pm = await session(browser, "pm1");
  const originalClock = readFileSync(clock, "utf8");
  try {
    freeze("2026-10-03T12:00:00+08:00");
    const page = await pm.newPage(), legacy: string[] = [];
    page.on("request", (request) => {
      const path = new URL(request.url()).pathname;
      if (/\/attendance\/(?:projects|submissions|batches)(?:\/|$)/.test(path) && path.startsWith("/api/")) legacy.push(path);
    });
    for (const bookmark of [`projects/${fixture.project.id}/month/2026-09`, "submissions/999", "batches", "batches/999"]) {
      const query = bookmark.startsWith("projects/") ? "" : "&month=2026-09";
      await page.goto(`/attendance/${bookmark}?owner=${pmId}${query}`);
      await expect(page).toHaveURL((url) => url.pathname === "/attendance" && url.searchParams.get("month") === "2026-09");
      await expect(page.getByRole("heading", { name: "PM 月度出勤", exact: true })).toBeVisible();
      await expect(page.getByRole("button", { name: "提报出勤", exact: true })).toBeEnabled();
    }
    expect(legacy).toEqual([]);
  } finally { writeFileSync(clock, originalClock, "utf8"); await pm.close(); }
});
