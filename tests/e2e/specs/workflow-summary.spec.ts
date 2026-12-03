import { expect, test } from "@playwright/test";

// Synthetic API fixtures verify simplified workflow list presentation; real permission aggregation is covered by Pytest.
test("workflow lists drive server stage filtering and remain within narrow viewports", async ({ page }, testInfo) => {
  const requests: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    requests.push(`${path}${url.search}`);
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
    else if (path.endsWith("/notifications/unread-count")) json = { unread_count: 0 };
    else if (path.endsWith("/applications/candidates")) json = { count: 0, items: [], can_claim: true };
    else if (path.endsWith("/applications") || path.endsWith("/trials")) json = { count: 0, items: [] };
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/applications");
  await expect(page.getByRole("region", { name: "立项申请表格区", exact: true })).toBeVisible();
  await expect(page.getByRole("searchbox", { name: "搜索立项申请", exact: true })).toBeVisible();
  await expect(page.locator(".workflow-summary")).toHaveCount(0);
  const pendingTab = page.getByRole("tab", { name: "待审核", exact: true });
  await pendingTab.click();
  await expect(pendingTab).toHaveAttribute("aria-selected", "true");
  await expect.poll(() => requests.some((entry) => entry.includes("/applications?") && entry.includes("stage=PENDING"))).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("application-summary.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/trials");
  await expect(page.getByRole("region", { name: "试标管理表格区", exact: true })).toBeVisible();
  await expect(page.getByRole("searchbox", { name: "搜索试标", exact: true })).toBeVisible();
  await expect(page.locator(".workflow-summary")).toHaveCount(0);
  const succeededTab = page.getByRole("tab", { name: "试标成功", exact: true });
  await succeededTab.click();
  await expect(succeededTab).toHaveAttribute("aria-selected", "true");
  await expect.poll(() => requests.some((entry) => entry.includes("/trials?") && entry.includes("status=SUCCEEDED"))).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("trial-summary.png"), fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  const tabs = page.getByRole("tab");
  const tabBoxes = await tabs.evaluateAll((nodes) => nodes.map((node) => {
    const rect = node.getBoundingClientRect();
    return { left: rect.left, right: rect.right, width: rect.width };
  }));
  expect(tabBoxes.length).toBe(5);
  expect(tabBoxes.every((box) => box.width > 0)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath("trial-summary-mobile.png"), fullPage: true });
});
