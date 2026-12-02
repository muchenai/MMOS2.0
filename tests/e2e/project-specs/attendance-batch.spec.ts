import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import {
  test,
  expect,
  type Browser,
  type BrowserContext,
  type Page,
} from "@playwright/test";
import type { components } from "../../../packages/api-client/src/generated/schema";
type Batch = components["schemas"]["AttendanceBatchOut"];
type Facts = components["schemas"]["AttendanceEffectivePage"];
const identities = JSON.parse(
  readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"),
);
const fixture = identities.attendance_batch;
const base = "/api/v1/annotation-projects/attendance";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
test.use({ actionTimeout: 15_000, screenshot: "only-on-failure" });
function owned(path: string, suffix: string) {
  if (
    !/^erp_e2e_[0-9a-f]{32}$/.test(process.env.POSTGRES_DB!) ||
    dirname(path) !== dirname(process.env.PROJECT_E2E_FIXTURES!) ||
    !path.endsWith(suffix)
  )
    throw new Error("Exact owned fixture required");
  return path;
}
function clock(now: string) {
  writeFileSync(
    owned(fixture.clock_path, "attendance-clock.json"),
    JSON.stringify({ now }),
    "utf8",
  );
}
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({
    storageState: identities[role].storage,
  });
  await context.route("**/*", (route) =>
    new URL(route.request().url()).hostname === "127.0.0.1"
      ? route.continue()
      : route.abort(),
  );
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}
async function write(
  context: BrowserContext,
  path: string,
  data: unknown,
  status = 200,
) {
  const csrf = (await context.cookies()).find(
    (cookie) => cookie.name === "erp_csrftoken",
  )!;
  const response = await context.request.post(path, {
    data,
    headers: { "X-CSRFToken": csrf.value, Origin: origin },
  });
  expect(response.status()).toBe(status);
  return response.json();
}
async function grant(
  admin: BrowserContext,
  person: number,
  codes: string[],
  scope = "self",
) {
  const configure = async (change: Record<string, unknown>) => {
    const preview = await write(
      admin,
      "/api/v1/iam/authorization/preview",
      change,
    );
    return write(admin, "/api/v1/iam/authorization/save", {
      ...change,
      preview_token: preview.preview_token,
    });
  };
  const role = await configure({
    kind: "role",
    name: `合成整表授权-${person}-${Date.now()}`,
    permission_codes: codes,
    is_active: true,
    reason: "隔离整表验收",
  });
  const change = {
    kind: "binding",
    role_id: role.id,
    target_type: "person",
    person_id: person,
    is_active: true,
    scopes: codes.map((permission_code) => ({ permission_code, scope })),
    reason: "隔离数据范围",
  };
  const saved = await configure(change);
  return { ...change, id: saved.id };
}
async function getBatch(context: BrowserContext, id: number): Promise<Batch> {
  const response = await context.request.get(`${base}/batches/${id}`);
  expect(response.status()).toBe(200);
  return response.json();
}
async function facts(context: BrowserContext, project: number): Promise<Facts> {
  const response = await context.request.get(
    `${base}/projects/${project}/effective?month=2026-09`,
  );
  expect(response.status()).toBe(200);
  return response.json();
}
async function action(
  page: Page,
  path: string,
  click: () => Promise<unknown>,
  status = 200,
): Promise<Batch> {
  const pending = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === path,
  );
  await click();
  const response = await pending;
  expect(response.status()).toBe(status);
  return response.json();
}
async function parse(page: Page) {
  await page.getByRole("button", { name: "提报出勤", exact: true }).click();
  const modal = page.getByRole("dialog", { name: "提报出勤", exact: true });
  await expect(
    modal.getByRole("radio", { name: "多项目整表导入（飞书）", exact: true }),
  ).toBeChecked();
  await expect(modal.getByLabel("提报项目", { exact: true })).toHaveCount(0);
  await modal.getByLabel("提报月份", { exact: true }).click();
  await page
    .locator(".ant-picker-dropdown:visible")
    .getByTitle("2026-09", { exact: true })
    .click();
  await modal
    .getByLabel("飞书出勤表格链接", { exact: true })
    .fill(fixture.table_url);
  const batch = await action(page, `${base}/batches`, () =>
    modal.getByRole("button", { name: "解析出勤表", exact: true }).click(),
  );
  await expect(modal.getByText("待核对确认", { exact: true })).toBeVisible();
  return { modal, batch };
}
test("whole-sheet two-project frozen confirmation, duplicate preservation, independent overdue review and stale/denied access", async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const protocolPath = owned(fixture.protocol_path, "attendance-protocol.json");
  const original = readFileSync(protocolPath, "utf8");
  const contexts: BrowserContext[] = [];
  try {
    clock("2026-10-03T20:00:00+08:00");
    const admin = await session(browser, "permission_admin"),
      pm = await session(browser, "pm1"),
      hr = await session(browser, "attendance_hr");
    contexts.push(admin, pm, hr);
    const pmBinding = await grant(admin, identities.pm1.person_id, [
      "annotation.view_monthly_attendance",
      "annotation.submit_monthly_attendance",
    ]);
    await grant(
      admin,
      identities.attendance_hr.person_id,
      ["annotation.review_monthly_attendance"],
      "all",
    );
    const page = await pm.newPage();
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto("/attendance");
    await page.getByRole("tab", { name: "出勤提报", exact: true }).click();
    const first = await parse(page);
    await expect(
      first.modal.getByText(
        "识别人数 2 人；源表 3 行；有效 3 行；异常 0 行。",
        { exact: true },
      ),
    ).toBeVisible();
    expect((await getBatch(pm, first.batch.id)).submissions).toHaveLength(0);
    const captures = resolve("../../.data/attendance-batch-ui");
    mkdirSync(captures, { recursive: true });
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-preview-1440.png`,
      ),
      fullPage: true,
    });
    await page.setViewportSize({ width: 375, height: 844 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    const bounds = await first.modal.boundingBox();
    expect(
      Boolean(bounds && bounds.x >= 0 && bounds.x + bounds.width <= 375),
    ).toBe(true);
    const body = first.modal.locator(".ant-modal-body");
    expect(
      await body.evaluate(
        (element) => element.scrollWidth <= element.clientWidth,
      ),
    ).toBe(true);
    const paragraphWidths = await first.modal
      .locator("p")
      .evaluateAll((elements) =>
        elements.map((element) => ({
          width: element.getBoundingClientRect().width,
          parent: element.closest(".ant-modal-body")!.clientWidth,
        })),
      );
    expect(paragraphWidths.every((item) => item.width <= item.parent)).toBe(
      true,
    );
    await body.evaluate((element) => {
      element.scrollTop = 0;
      element.scrollLeft = 0;
    });
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-preview-375-top.png`,
      ),
      fullPage: true,
    });
    await first.modal
      .getByRole("button", { name: "确认提交有效行", exact: true })
      .scrollIntoViewIfNeeded();
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-preview-375.png`,
      ),
      fullPage: true,
    });
    expect(
      await body.evaluate(
        (element) => element.scrollWidth <= element.clientWidth,
      ),
    ).toBe(true);
    const submitted = await action(
      page,
      `${base}/batches/${first.batch.id}/confirm`,
      () =>
        first.modal
          .getByRole("button", { name: "确认提交有效行", exact: true })
          .click(),
    );
    expect(submitted.status).toBe("COMPLETED");
    expect(submitted.submissions).toHaveLength(2);
    const [a, b] = fixture.projects;
    const originalA = await facts(pm, a.id),
      originalB = await facts(pm, b.id);
    expect(originalA.count).toBe(2);
    expect(originalB.count).toBe(1);
    await expect(
      first.modal.getByText("已提交子单处理完成", { exact: true }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page
      .getByRole("tab", { name: "整表导入批次", exact: true })
      .click();
    await expect(page).toHaveURL(/\/attendance\/batches$/);
    await page
      .getByRole("button", { name: "查看详情", exact: true })
      .first()
      .click();
    await expect(page.getByRole("heading", {
      name: "整表导入批次详情",
      exact: true,
    })).toBeVisible();
    await expect(
      page.getByText("已提交子单处理完成", { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "确认提交有效行", exact: true }),
    ).toHaveCount(0);
    await page
      .getByRole("button", { name: "返回出勤提报", exact: true })
      .click();
    await expect(
      page.getByRole("tab", { name: "整表导入批次", selected: true }),
    ).toBeVisible();
    await page
      .getByRole("tab", { name: "提报记录", exact: true })
      .click();
    const payload = JSON.parse(original);
    payload.sheet.values.push([...payload.sheet.values[3]]);
    payload.sheet.values[5][8] = "合成整表项目乙旧名";
    payload.sheet.revision = "43";
    writeFileSync(protocolPath, JSON.stringify(payload), "utf8");
    clock("2026-10-04T00:00:00+08:00");
    const late = await parse(page);
    await expect(
      late.modal.getByText("同一人员重复", { exact: true }).first(),
    ).toBeVisible();
    await expect(
      late.modal.getByRole("button", { name: "确认提交有效行", exact: true }),
    ).toBeDisabled();
    await late.modal
      .getByLabel("确认排除异常行并保留原有效值", { exact: true })
      .check();
    const pending = await action(
      page,
      `${base}/batches/${late.batch.id}/confirm`,
      () =>
        late.modal
          .getByRole("button", { name: "确认提交有效行", exact: true })
          .click(),
    );
    expect(pending.status).toBe("PENDING_REVIEW");
    expect(pending.error_count).toBe(2);
    expect(pending.valid_count).toBe(2);
    expect((await facts(pm, a.id)).items.map((row) => row.row_id)).toEqual(
      originalA.items.map((row) => row.row_id),
    );
    expect((await facts(pm, b.id)).items[0].row_id).toBe(
      originalB.items[0].row_id,
    );
    expect(
      (await hr.request.get(`${base}/batches/${late.batch.id}`)).status(),
    ).toBe(403);
    const hrPage = await hr.newPage();
    for (const child of pending.submissions) {
      const detail = await (
        await pm.request.get(`${base}/submissions/${child.id}`)
      ).json();
      await hrPage.goto(`/todos/${detail.todo_id}`);
      if (child.project_id === a.id)
        await action(hrPage, `${base}/submissions/${child.id}/review`, () =>
          hrPage.getByRole("button", { name: "通过出勤", exact: true }).click(),
        );
      else {
        await hrPage
          .getByLabel("出勤处理原因", { exact: true })
          .fill("合成源表需要核对");
        await action(hrPage, `${base}/submissions/${child.id}/review`, () =>
          hrPage.getByRole("button", { name: "驳回出勤", exact: true }).click(),
        );
      }
    }
    expect((await getBatch(pm, late.batch.id)).status).toBe(
      "PARTIALLY_REJECTED",
    );
    expect(
      (await facts(pm, a.id)).items.find(
        (row) => row.employee_no === "SYNTH-PM1",
      )!.row_id,
    ).toBe(
      originalA.items.find((row) => row.employee_no === "SYNTH-PM1")!.row_id,
    );
    expect((await facts(pm, b.id)).items[0].row_id).toBe(
      originalB.items[0].row_id,
    );
    await expect(late.modal.getByText(/异常行已排除/)).toBeVisible();
    await page.keyboard.press("Escape");
    writeFileSync(protocolPath, original, "utf8");
    const stale = await parse(page);
    const current = await getBatch(pm, stale.batch.id);
    await write(pm, `${base}/batches/${current.id}/preview`, {
      version: current.version,
      role_choices: {},
    });
    await action(
      page,
      `${base}/batches/${current.id}/confirm`,
      () =>
        stale.modal
          .getByRole("button", { name: "确认提交有效行", exact: true })
          .click(),
      409,
    );
    await expect(
      stale.modal.getByText(/预览已变化或已有待处理申请/),
    ).toBeVisible();
    await expect(
      stale.modal.getByLabel("飞书出勤表格链接", { exact: true }),
    ).toHaveValue(fixture.table_url);
    await stale.modal
      .getByRole("button", { name: "重新预览", exact: true })
      .click();
    await expect(
      stale.modal.getByRole("button", { name: "确认提交有效行", exact: true }),
    ).toBeEnabled();
    // Authorization removal changes real IAM state under the existing session.
    const revoked = { ...pmBinding, is_active: false, reason: "隔离撤权验收" };
    const preview = await write(
      admin,
      "/api/v1/iam/authorization/preview",
      revoked,
    );
    await write(admin, "/api/v1/iam/authorization/save", {
      ...revoked,
      preview_token: preview.preview_token,
    });
    await action(
      page,
      `${base}/batches/${current.id}/confirm`,
      () =>
        stale.modal
          .getByRole("button", { name: "确认提交有效行", exact: true })
          .click(),
      403,
    );
    await expect(stale.modal).toHaveCount(0);
    expect(
      (await pm.request.get(`${base}/batches/${current.id}`)).status(),
    ).toBe(403);
    const restored = { ...pmBinding, reason: "隔离恢复授权" };
    const restorePreview = await write(
      admin,
      "/api/v1/iam/authorization/preview",
      restored,
    );
    await write(admin, "/api/v1/iam/authorization/save", {
      ...restored,
      preview_token: restorePreview.preview_token,
    });
  } finally {
    writeFileSync(protocolPath, original, "utf8");
    writeFileSync(
      owned(fixture.clock_path, "attendance-clock.json"),
      "{}",
      "utf8",
    );
    await Promise.allSettled(contexts.map((context) => context.close()));
  }
});
