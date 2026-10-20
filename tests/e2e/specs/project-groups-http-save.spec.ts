import { expect, test } from "@playwright/test";

test("project group configuration saves and retries on HTTP without randomUUID", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(crypto, "randomUUID", { value: undefined, configurable: true }));
  const requests: Record<string, unknown>[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const config = { sync_config_id: 8, company_id: 2, company_name: "合成公司", tenant_name: "合成租户", app_id: "synthetic", version: 3, enabled: true, ceo_person_id: 7, ceo_label: "合成CEO", pmo_department_id: 9, pmo_department_label: "合成PMO部门", execution_enabled: false };
  // Intercept every API call so this regression cannot save real configuration or create groups.
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (route.request().method() === "PUT" && path.endsWith("/project-groups/configurations/8")) {
      requests.push(route.request().postDataJSON());
      if (requests.length === 1) return route.fulfill({ status: 500, json: { detail: "模拟网络中断，请重试" } });
      return route.fulfill({ json: { ...config, version: 4 } });
    }
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, user: { id: 1, display_name: "测试管理员", employee_no: "TEST", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "GRANULAR", operations: { "integration.configure_project_groups": true } };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/project-groups/configurations")) json = [config];
    else if (path.endsWith("/project-groups/configurations/8/options")) json = { people: [{ id: 7, label: "合成CEO" }], departments: [{ id: 9, label: "合成PMO部门" }] };
    else return route.fulfill({ status: 404, json: {} });
    await route.fulfill({ json });
  });
  await page.goto("/project-group-settings");
  expect(await page.evaluate(() => typeof crypto.randomUUID)).toBe("undefined");
  await expect(page.getByText("合成CEO", { exact: true })).toBeVisible();
  const save = page.getByRole("button", { name: "保存配置", exact: true });
  await save.click();
  await expect(page.getByText("模拟网络中断，请重试", { exact: true })).toBeVisible();
  await expect(page.getByText("合成PMO部门", { exact: true })).toBeVisible();
  await save.click();
  await expect(page.getByText("配置已保存", { exact: true })).toBeVisible();
  expect(requests).toHaveLength(2);
  expect(requests[0]).toMatchObject({ version: 3, enabled: true, ceo_person_id: 7, pmo_department_id: 9, idempotency_key: expect.stringMatching(/^[0-9a-f]{32}$/) });
  expect(requests[1]).toEqual(requests[0]);
  expect(errors).toEqual([]);
});
