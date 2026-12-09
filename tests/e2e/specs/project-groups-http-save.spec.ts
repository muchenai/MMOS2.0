import { expect, test } from "@playwright/test";

test("project group configuration saves and retries on HTTP without randomUUID", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(crypto, "randomUUID", { value: undefined, configurable: true }));
  const requests: Record<string, unknown>[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const automaticMembers = [
    { code: "pm", label: "责任 PM", description: "立项申请指定的项目经理（子项目为子项目责任 PM）；自动入群并设为群主", group_role: "OWNER", required: true },
    { code: "pa", label: "PA", description: "立项申请填写的 PA（支持多人），未填时不拉入", group_role: "MEMBER", required: false },
    { code: "qa_lead", label: "QA 负责人", description: "立项申请填写的 QA 负责人（支持多人），未填时不拉入", group_role: "MEMBER", required: false },
    { code: "deputy_pm", label: "代理 PM", description: "立项申请填写的代理 PM，未填时不拉入", group_role: "MEMBER", required: false },
    { code: "mentor_pm", label: "带教 PM", description: "立项申请填写的带教 PM，未填时不拉入", group_role: "MEMBER", required: false },
    { code: "initiator", label: "立项发起人", description: "提交该次立项申请的操作人，与项目角色重复时自动去重", group_role: "MEMBER", required: true },
    { code: "bot", label: "项目应用机器人", description: "负责创建并核验项目群的应用机器人，自动入群", group_role: "BOT", required: true },
  ];
  let config = { sync_config_id: 8, company_id: 2, company_name: "合成公司", tenant_name: "合成租户", app_id: "synthetic", version: 3, enabled: true, person_ids: [7], people: [{ id: 7, label: "合成CEO" }], department_ids: [9], departments: [{ id: 9, label: "合成PMO部门" }], automatic_members: automaticMembers, execution_enabled: false };
  // Intercept every API call so this regression cannot save real configuration or create groups.
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (route.request().method() === "PUT" && path.endsWith("/project-groups/configurations/8")) {
      requests.push(route.request().postDataJSON());
      if (requests.length === 1) return route.fulfill({ status: 500, json: { detail: "模拟网络中断，请重试" } });
      const { person_ids, department_ids } = route.request().postDataJSON();
      config = { ...config, version: 4, person_ids, department_ids,
        people: [...config.people, { id: 8, label: "张三 · E008" }],
        departments: [...config.departments, { id: 10, label: "交付中心" }],
      };
      return route.fulfill({ json: config });
    }
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, user: { id: 1, display_name: "测试管理员", employee_no: "TEST", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "GRANULAR", operations: { "integration.configure_project_groups": true } };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/project-groups/configurations")) json = [config];
    else if (path.endsWith("/project-groups/configurations/8/options")) json = { people: [{ id: 7, label: "合成CEO" }, { id: 8, label: "张三 · E008" }], departments: [{ id: 9, label: "合成PMO部门" }, { id: 10, label: "交付中心" }] };
    else return route.fulfill({ status: 404, json: {} });
    await route.fulfill({ json });
  });
  await page.goto("/project-group-settings");
  expect(await page.evaluate(() => typeof crypto.randomUUID)).toBe("undefined");
  await expect(page.getByText("合成CEO", { exact: true })).toBeVisible();
  const autoMembers = page.getByRole("region", { name: "默认自动拉入人员", exact: true });
  await expect(autoMembers).toBeVisible();
  await expect(autoMembers.getByText("责任 PM", { exact: true })).toBeVisible();
  await expect(autoMembers.getByText("自动设为群主", { exact: true })).toBeVisible();
  await expect(autoMembers.getByText("PA", { exact: true })).toBeVisible();
  await expect(autoMembers.getByText("QA 负责人", { exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: "额外加入的人员" }).click();
  await page.locator(".ant-select-item-option-content").getByText("张三 · E008", { exact: true }).click();
  await page.getByRole("combobox", { name: "额外加入的人员" }).press("Escape");
  await page.getByRole("combobox", { name: "额外加入的部门" }).click();
  await page.locator(".ant-select-item-option-content").getByText("交付中心", { exact: true }).click();
  await page.getByRole("combobox", { name: "额外加入的部门" }).press("Escape");
  const save = page.getByRole("button", { name: "保存配置", exact: true });
  await save.click();
  await expect(page.getByText("模拟网络中断，请重试", { exact: true })).toBeVisible();
  await expect(page.locator(".ant-select-selection-item-content").getByText("合成PMO部门", { exact: true })).toBeVisible();
  const refreshed = page.waitForResponse(response => response.request().method() === "GET" && new URL(response.url()).pathname.endsWith("/project-groups/configurations"));
  await save.click();
  expect((await (await refreshed).json())[0]).toMatchObject({ version: 4, person_ids: [7, 8], department_ids: [9, 10] });
  await expect(page.getByText("模拟网络中断，请重试", { exact: true })).toBeHidden();
  await expect(page.locator(".ant-select-selection-item-content").getByText("交付中心", { exact: true })).toBeVisible();
  expect(requests).toHaveLength(2);
  expect(requests[0]).toMatchObject({ version: 3, enabled: true, person_ids: [7, 8], department_ids: [9, 10], idempotency_key: expect.stringMatching(/^[0-9a-f]{32}$/) });
  expect(requests[1]).toEqual(requests[0]);
  expect(errors).toEqual([]);
});
