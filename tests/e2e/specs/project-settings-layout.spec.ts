import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { legacyCapabilities } from "../../../apps/web-admin/src/test/fixtures";

for (const width of [1440, 900, 390]) {
  test(`project settings categories and form layout at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await pearlBlueApi(page);
    const departmentName = "合成项目交付与多语种数据质量联合审批支持部门（华东区域及跨团队协作）";
    const candidate = { person_id: 7, user_id: 8, name: "合成审批人员", sources: [{ kind: "person", id: 7, name: "合成审批人员", include_descendants: false }, { kind: "department", id: 9, name: departmentName, include_descendants: true }], eligible: true, exclusion_reason: "", can_approve: true, can_return: true };
    const policies = ["ORDINARY", "SUBPROJECT"].map(project_type => ({ project_type, configured: true, enabled: true, version: 1, person_ids: [7], departments: [{ id: 9, include_descendants: true }], department_labels: [{ id: 9, name: departmentName }], candidates: [candidate], history: [{ version: 1, created_at: "2026-10-22T00:00:00Z", actor_id: 1, enabled: true, reason: "合成配置记录" }] }));
    const previewBodies: unknown[] = [];
    const responses: Record<string, unknown> = {
      "/api/v1/annotation-projects/capabilities": { ...legacyCapabilities, operations: { "approval.configure_project_approval": true, "integration.configure_project_groups": true, "approval.reassign_project_approval": true } },
      "/api/v1/approvals/project-routing": { items: policies, count: 2 },
      "/api/v1/integrations/project-groups/configurations": [],
      "/api/v1/approvals/project-routing-tasks": { items: [], count: 0 },
    };
    await page.route("**/api/**", route => {
      const request = route.request();
      const url = new URL(request.url());
      if (request.method() === "POST" && url.pathname === "/api/v1/approvals/project-routing/ORDINARY/preview") {
        previewBodies.push(request.postDataJSON());
        return route.fulfill({ json: { candidates: [candidate], preview_token: "synthetic-layout-preview" } });
      }
      if (request.method() === "GET" && url.pathname === "/api/v1/approvals/project-routing/options") {
        return route.fulfill({ json: { items: url.searchParams.get("kind") === "department" ? [{ id: 9, name: departmentName }] : [{ id: 7, name: "合成审批人员" }], count: 1 } });
      }
      const data = responses[url.pathname];
      return data && request.method() === "GET" ? route.fulfill({ json: data }) : route.fallback();
    });
    await page.goto("/project-group-settings");
    await expect(page.getByRole("tab", { name: "立项审批", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByLabel("变更原因", { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "审批设置", exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "审批人员", exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "变更说明", exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "审批设置", exact: true })).toContainText("停用将阻止需要审批的新提交，旧待办继续处理");
    await expect(page.locator(".routing-settings-toolbar .routing-policy-status")).toBeVisible();
    await expect(page.locator("footer.routing-settings-actions").getByRole("button", { name: "保存并生效", exact: true })).toBeDisabled();
    const includeDescendants = page.getByRole("checkbox", { name: `${departmentName} 包含子部门`, exact: true });
    await expect(includeDescendants).toBeChecked();
    await expect(page.getByRole("cell", { name: "合成审批人员", exact: true })).toHaveCount(0);
    const people = await page.getByRole("combobox", { name: "指定人员" }).boundingBox();
    const departments = await page.getByRole("combobox", { name: "指定部门" }).boundingBox();
    expect(people).not.toBeNull(); expect(departments).not.toBeNull();
    // Container queries measure the content box. clientWidth includes the panel padding.
    const inlineSize = await page.locator(".routing-settings").evaluate(element => {
      const style = getComputedStyle(element);
      return element.getBoundingClientRect().width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
        - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth);
    });
    if (width > 600 && inlineSize > 560) expect(Math.abs(people!.y - departments!.y)).toBeLessThan(2);
    else expect(departments!.y).toBeGreaterThan(people!.y + people!.height);
    await page.getByLabel("变更原因", { exact: true }).fill("调整审批人员");
    await expect(page.getByRole("button", { name: "保存并生效", exact: true })).toBeDisabled();
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: test.info().outputPath(`project-settings-${width}.png`), fullPage: true, animations: "disabled" });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await page.getByRole("button", { name: "核对审批人", exact: true }).click();
    const preview = page.getByRole("region", { name: "审批人核对", exact: true });
    await expect(preview).toBeVisible();
    await expect(preview.getByRole("cell", { name: "合成审批人员", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "保存并生效", exact: true })).toBeEnabled();
    expect(previewBodies).toEqual([{ version: 1, enabled: true, person_ids: [7], departments: [{ id: 9, include_descendants: true }], reason: "调整审批人员" }]);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: test.info().outputPath(`project-settings-preview-${width}.png`), fullPage: true, animations: "disabled" });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await page.getByLabel("变更原因", { exact: true }).fill("预览后再次调整审批范围");
    await expect(preview).toHaveCount(0);
    await expect(page.getByRole("button", { name: "保存并生效", exact: true })).toBeDisabled();
    await page.getByRole("button", { name: /当前可审批人员/ }).click();
    await expect(page.getByRole("cell", { name: "合成审批人员", exact: true })).toBeVisible();
    await page.getByRole("button", { name: /修改记录/ }).click();
    await expect(page.getByText("合成配置记录", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    const projectTypes = page.getByRole("radiogroup", { name: "项目类型", exact: true });
    const subproject = projectTypes.getByRole("radio", { name: "子项目", exact: true });
    await projectTypes.getByText("子项目", { exact: true }).click();
    await expect(subproject).toBeChecked();
    await expect(page.getByRole("cell", { name: "合成审批人员", exact: true })).toHaveCount(0);
    await page.getByRole("tab", { name: "自动建群", exact: true }).click();
    await expect(page.getByText("暂无可用的建群公司配置，请联系管理员完成飞书企业开通。")).toBeVisible();
    await expect(page.getByLabel("变更原因", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "待办改派", exact: true })).toHaveCount(0);
    expect(guard.unexpected).toEqual([]); expect(guard.errors).toEqual([]);
  });
}
