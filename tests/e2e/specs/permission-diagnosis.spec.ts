import { expect, test, type Page } from "@playwright/test";
import type { components } from "../../../packages/api-client/src/generated/schema";
import { legacyCapabilities } from "../../../apps/web-admin/src/test/fixtures";
import { pearlBlueApi } from "../fixtures/pearl-blue";

type Diagnosis = components["schemas"]["PermissionDiagnosisOut"];
type Input = components["schemas"]["PermissionDiagnosisInput"];
const path = "/api/v1/iam/authorization/diagnosis";
const objectLabel = "SYNTH-031 · " + "合成长名称项目审批与权限核验".repeat(12);
const person = { id: 7, name: "合成诊断人员", employee_no: "SYNTH-007", status: "ACTIVE" };

function response(body: Input): Diagnosis {
  const cost = body.operation === "project_cost.view";
  return {
    evaluated_at: "2026-11-06T10:00:00Z", evaluator_id: 1, person_id: body.person_id,
    person_name: person.name, subject_user_id: 17, permissions_mode: "GRANULAR",
    authorization_revision: 8, object_type: body.object_type, object_id: body.object_id,
    object_label: objectLabel, object_version: 4, operation: body.operation,
    outcome: cost ? "allowed" : "conditional", entry: cost ? "view" : "approve", submission_mode: null,
    checks: [
      { key: "identity", layer: "identity", state: "pass", reason_code: "identity_ready", label: "登录关联有效", detail: "", blocking: true },
      { key: "permission", layer: "permission", state: "pass", reason_code: "permission_ready", label: "操作权限有效", detail: "", blocking: true },
      { key: "scope", layer: "scope", state: "pass", reason_code: "scope_match", label: "匹配本对象", detail: "", blocking: true },
      { key: "business", layer: "business", state: "pass", reason_code: "state_ready", label: "当前业务状态符合要求", detail: "", blocking: true },
      ...(!cost ? [{ key: "input", layer: "input" as const, state: "pending" as const, reason_code: "payload_pending", label: "提交资料待校验", detail: "真实操作时重新校验", blocking: true }] : []),
    ],
    permissions: [{ code: cost ? "annotation.view_project_cost" : "annotation.approve_application", label: "合成操作权限", effective_scope: "all", allowed: true, sources: [
      { reference: "binding:1", kind: "binding", label: "当前授权", effect: "allow", scope: "all", state: "effective", matches_object: true, valid_from: null, valid_until: null },
      { reference: "binding:2", kind: "binding", label: "历史授权", effect: "allow", scope: "all", state: "expired", matches_object: true, valid_from: null, valid_until: "2026-10-01T00:00:00Z" },
      { reference: "exception:3", kind: "exception", label: "本人范围禁止", effect: "deny", scope: "self", state: "effective", matches_object: false, valid_from: null, valid_until: null },
    ] }],
    versions: [{ kind: body.object_type, id: body.object_id, version: 4 }],
    field_access: cost ? [
      { key: "cost", label: "成本汇总", allowed: true, reason_codes: [] },
      { key: "details", label: "人员成本明细", allowed: false, reason_codes: ["details_denied"] },
    ] : [],
    pending_checks: cost ? [] : ["提交资料待校验"], suggestions: ["review_authorization", "https://untrusted.invalid/ignored"],
  };
}

async function select(page: Page, label: string, option: string) {
  await page.getByRole("combobox", { name: label, exact: true }).click();
  await page.locator(".ant-select-item-option-content").getByText(option, { exact: true }).click();
}

async function syntheticApi(page: Page, canDiagnose = true) {
  const guard = await pearlBlueApi(page);
  const submitted: Input[] = [];
  let denied = false;
  await page.route("**/api/**", route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === path && request.method() === "POST") {
      const body = request.postDataJSON() as Input;
      submitted.push(body);
      return route.fulfill({ status: denied ? 403 : 200, json: denied ? { detail: "synthetic denial" } : response(body) });
    }
    if (request.method() !== "GET") return route.fallback();
    if (url.pathname === "/api/v1/annotation-projects/capabilities") return route.fulfill({ json: {
      ...legacyCapabilities, permissions_mode: "GRANULAR", view_permission_management: true,
      manage_permission_management: true, operations: { "iam.diagnose_object_permissions": canDiagnose },
    } });
    if (url.pathname === "/api/v1/iam/authorization/people-options") return route.fulfill({ json: [person] });
    if (url.pathname === `${path}/options`) return route.fulfill({ json: { count: 1, items: [{ id: 31, label: objectLabel }] } });
    return route.fallback();
  });
  return { ...guard, submitted, deny: () => { denied = true; } };
}

for (const width of [1440, 390]) {
  test(`permission diagnosis uses explicit actions and clears denied results at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await syntheticApi(page);
    await page.goto("/permissions");
    // Focus scrolls the Ant Design tab strip without relying on its overflow menu.
    const tab = page.getByRole("tab", { name: /操作诊断/ });
    await tab.focus();
    await tab.press("Enter");
    await select(page, "诊断人员", "合成诊断人员 SYNTH-007");
    await select(page, "诊断单据", objectLabel);
    expect(guard.submitted).toEqual([]);
    await page.getByRole("button", { name: "开始诊断", exact: true }).click();
    const result = page.getByRole("region", { name: "诊断结果", exact: true });
    await expect(result.getByText("有条件通过", { exact: true })).toBeVisible();
    await result.getByRole("button", { name: "检查详情" }).click();
    for (const label of ["身份与登录", "操作权限", "对象范围", "业务条件", "输入与并发校验"])
      await expect(result.getByRole("heading", { name: label, exact: true })).toBeVisible();
    await expect(result.getByText("已过期", { exact: true })).toBeVisible();
    await expect(result.getByText("明确禁止", { exact: true })).toBeVisible();
    await expect(result.getByRole("link", { name: "查看授权配置" })).toHaveAttribute("href", "/permissions");
    await expect(result.locator('a[href^="https://untrusted"]')).toHaveCount(0);
    expect(guard.submitted).toEqual([{ person_id: 7, object_type: "application", object_id: 31, operation: "application.approve" }]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
    if (width === 1440) {
      const sources = result.getByRole("region", { name: "授权来源", exact: true });
      await expect(sources.getByRole("columnheader")).toHaveText(["权限", "本对象判定", "来源及有效期"]);
      // Desktop shows every source column without falling back to horizontal table scrolling.
      const overflow = await sources.locator(".ant-table-content").evaluate(element => element.scrollWidth - element.clientWidth);
      expect(overflow).toBeLessThanOrEqual(1);
    }
    await page.screenshot({ path: test.info().outputPath(`diagnosis-${width}.png`), fullPage: true, animations: "disabled" });

    await select(page, "诊断方向", "项目成本查看");
    await expect(result).toHaveCount(0);
    await expect(page.getByRole("button", { name: "开始诊断", exact: true })).toBeDisabled();
    await select(page, "诊断单据", objectLabel);
    await page.getByRole("button", { name: "开始诊断", exact: true }).click();
    await expect(result.getByText("当前条件通过", { exact: true })).toBeVisible();
    await expect(result.getByRole("row").filter({ hasText: "人员成本明细" }).getByText("不可见", { exact: true })).toBeVisible();
    await expect(result).not.toContainText(/¥|￥|工资金额|报价金额/);
    expect(guard.submitted[1].operation).toBe("project_cost.view");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
    guard.deny();
    await page.getByRole("button", { name: "开始诊断", exact: true }).click();
    await expect(page.getByText("诊断权限已失效，请刷新页面确认当前权限", { exact: true })).toBeVisible();
    await expect(result).toHaveCount(0);
    await expect(page.getByRole("button", { name: "开始诊断", exact: true })).toHaveCount(0);
    expect(guard.submitted).toHaveLength(3);
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}

test("ordinary permission managers do not receive the operation diagnosis entry", async ({ page }) => {
  const guard = await syntheticApi(page, false);
  await page.goto("/permissions");
  await expect(page.getByRole("tab", { name: "角色管理", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "操作诊断", exact: true })).toHaveCount(0);
  expect(guard.submitted).toEqual([]);
  expect(guard.unexpected).toEqual([]);
  expect(guard.errors).toEqual([]);
});
