import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { legacyCapabilities } from "../../../apps/web-admin/src/test/fixtures";

for (const width of [1440, 390]) {
  test(`project settings categories and form layout at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await pearlBlueApi(page);
    const candidate = { person_id: 7, user_id: 8, name: "合成审批人员", sources: [{ kind: "person", id: 7, name: "合成审批人员", include_descendants: false }], eligible: true, exclusion_reason: "", can_approve: true, can_return: true };
    const policies = ["ORDINARY", "SUBPROJECT"].map(project_type => ({ project_type, configured: true, enabled: true, version: 1, person_ids: [7], departments: [], candidates: [candidate], history: [{ version: 1, created_at: "2026-10-22T00:00:00Z", actor_id: 1, enabled: true, reason: "合成配置记录" }] }));
    const responses: Record<string, unknown> = {
      "/api/v1/annotation-projects/capabilities": { ...legacyCapabilities, operations: { "approval.configure_project_approval": true, "integration.configure_project_groups": true, "approval.reassign_project_approval": true } },
      "/api/v1/approvals/project-routing": { items: policies, count: 2 },
      "/api/v1/approvals/project-routing/options": { items: [{ id: 7, name: "合成审批人员" }], count: 1 },
      "/api/v1/integrations/project-groups/configurations": [],
      "/api/v1/approvals/project-routing-tasks": { items: [], count: 0 },
    };
    await page.route("**/api/**", route => {
      const data = responses[new URL(route.request().url()).pathname];
      return data && route.request().method() === "GET" ? route.fulfill({ json: data }) : route.fallback();
    });
    await page.goto("/project-group-settings");
    await expect(page.getByRole("tab", { name: "立项审批", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByLabel("变更原因", { exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "合成审批人员", exact: true })).toHaveCount(0);
    const people = await page.getByRole("combobox", { name: "指定人员" }).boundingBox();
    const departments = await page.getByRole("combobox", { name: "指定部门" }).boundingBox();
    expect(people).not.toBeNull(); expect(departments).not.toBeNull();
    if (width > 600) expect(Math.abs(people!.y - departments!.y)).toBeLessThan(2);
    else expect(departments!.y).toBeGreaterThan(people!.y + people!.height);
    await page.getByLabel("变更原因", { exact: true }).fill("调整审批人员");
    await expect(page.getByRole("button", { name: "发布配置", exact: true })).toBeDisabled();
    await page.screenshot({ path: test.info().outputPath(`project-settings-${width}.png`), fullPage: true });
    await page.getByRole("button", { name: /已发布冻结候选/ }).click();
    await expect(page.getByRole("cell", { name: "合成审批人员", exact: true })).toBeVisible();
    await page.getByRole("button", { name: /配置历史/ }).click();
    await expect(page.getByText("合成配置记录", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await page.getByRole("tab", { name: "自动建群", exact: true }).click();
    await expect(page.getByText("暂无已验证的同步配置，请联系集成管理员完成公司与租户验证。")).toBeVisible();
    await expect(page.getByLabel("变更原因", { exact: true })).toHaveCount(0);
    await page.getByRole("tab", { name: "待办改派", exact: true }).click();
    await expect(page.getByRole("heading", { name: "待办改派", exact: true })).toBeVisible();
    expect(guard.unexpected).toEqual([]); expect(guard.errors).toEqual([]);
  });
}
