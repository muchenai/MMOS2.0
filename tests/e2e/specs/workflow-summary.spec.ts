import { expect, test } from "@playwright/test";

// Synthetic API fixtures verify presentation; real permission aggregation is covered by Pytest.
test("workflow summaries show full totals and remain within narrow viewports", async ({ page }, testInfo) => {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = {
      authenticated: true, configured: true, sso_enabled: true,
      user: { id: 1, display_name: "统计验收", employee_no: "TEST001", permissions: [] },
    };
    else if (path.endsWith("/capabilities")) json = {
      permissions_mode: "LEGACY", operations: {},
      can_view_projects: true, can_edit_projects: true, manage_all_projects: true,
      manage_customers: false, manage_people: false, manage_person_links: false, person_id: 1,
    };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/applications/summary")) json = { visible: 32, pending: 12, my_drafts: 3, my_returned: 2 };
    else if (path.endsWith("/trials/summary")) json = { in_progress: 24, retrospective: 3, succeeded: 16, failed: 2 };
    else if (path.endsWith("/applications/candidates")) json = { count: 0, items: [], can_claim: true };
    else if (path.endsWith("/applications") || path.endsWith("/trials")) json = { count: 0, items: [] };
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/applications");
  await expect(page.getByLabel("待审核数量", { exact: true })).toHaveText("12");
  await expect(page.getByLabel("可见申请数量", { exact: true })).toHaveCount(0);
  await expect(page.locator(".workflow-summary .commercial-stat")).toHaveCount(3);
  await page.getByRole("tab", { name: "待审核", exact: true }).click();
  await expect(page.getByLabel("待审核数量", { exact: true })).toHaveText("12");
  await page.screenshot({ path: testInfo.outputPath("application-summary.png"), fullPage: true });
  await page.goto("/trials");
  await expect(page.getByLabel("试标成功数量", { exact: true })).toHaveText("16");
  await expect(page.getByRole("region", { name: "权限范围内统计" }).locator(".commercial-stat")).toHaveCount(4);
  await page.screenshot({ path: testInfo.outputPath("trial-summary.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  const cards = page.locator(".workflow-summary .commercial-stat");
  const boxes = await cards.evaluateAll((nodes) => nodes.map((node) => {
    const rect = node.getBoundingClientRect();
    return { top: rect.top, left: rect.left, right: rect.right };
  }));
  expect(boxes[0].top).toBe(boxes[1].top);
  expect(boxes[2].top).toBeGreaterThan(boxes[0].top);
  expect(boxes.every((box) => box.left >= 0 && box.right <= 390)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath("trial-summary-mobile.png"), fullPage: true });
});
