import { expect, test } from "@playwright/test";

// Synthetic API fixtures exercise the real UI without writing business attendance.
const name = "多语种智能语音数据采集与高精度标注质量评估项目（全国多区域协作交付及专项复核阶段）".repeat(3);
for (const width of [1440, 390]) {
  test(`attendance project names remain readable at ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await page.route("**/api/v1/**", async route => {
      const path = new URL(route.request().url()).pathname;
      let json: unknown = { count: 0, items: [] };
      if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "界面验证", employee_no: "TEST", permissions: [] } };
      else if (path.endsWith("/attendance/capabilities")) json = { can_submit: true, can_read: true, selectable_months: ["2026-10"] };
      else if (path.endsWith("/capabilities")) json = { permissions_mode: "GRANULAR", operations: { "annotation.submit_monthly_attendance": true, "annotation.view_monthly_attendance": true } };
      else if (path.endsWith("/attendance/projects")) json = { count: 1, items: [{ project_id: 12, project_code: "HIDDEN-P12", project_name: name, can_submit: true, can_read: true }] };
      else if (path.endsWith("/roster")) json = { project_id: 12, project_code: "HIDDEN-P12", project_name: name, month: "2026-10", pm_name: "测试PM", can_submit: true, can_read: true, items: [] };
      await route.fulfill({ json });
    });
    await page.goto("/attendance");
    await page.getByRole("button", { name: "提报出勤", exact: true }).click();
    await page
      .getByRole("dialog", { name: "提报出勤", exact: true })
      .getByText("单项目 · 飞书表格导入", { exact: true })
      .click();
    await page.getByLabel("提报项目", { exact: true }).click();
    const option = page.locator(".ant-select-item-option-content").filter({ hasText: name });
    await expect(option).toHaveText(name);
    await expect(option).not.toContainText("HIDDEN-P12");
    await expect.poll(() => option.evaluate(el => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`dropdown-${width}.png`) });
    await option.click();
    await expect(page.locator('.attendance-submit-project-popup')).toBeHidden();
    const selected = page.locator(".attendance-submit-project-select .ant-select-content");
    await expect(selected).toHaveText(name);
    await expect.poll(() => selected.evaluate(el => el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1)).toBe(true);
    await expect.poll(() => selected.evaluate(el => {
      const box = el.getBoundingClientRect();
      const parent = el.closest('.ant-select')!.getBoundingClientRect();
      return box.top >= parent.top && box.bottom <= parent.bottom + 1 && parent.right <= innerWidth;
    })).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`selected-${width}.png`) });
  });
}
