import { expect, test } from "@playwright/test";

const job = "AI训练与评测专员（线上实习生）";
const employeeNo = "MCE00002483";

// 用合成数据驱动真实 ECharts 和抽屉表格；jsdom 无法测量裁切、视口或文字折行。
test("岗位长名称的悬停提示和窄屏抽屉的员工编号均完整显示", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const dimension = url.searchParams.get("dimension") ?? "department";
    const card = { people_count: 1, event_count: 0 };
    const json = path.endsWith("/iam/session")
      ? { authenticated: true, configured: true, user: { id: 1, display_name: "合成账号", permissions: [] } }
      : path.endsWith("/operations/capabilities") ? { can_view: false }
      : path.endsWith("/capabilities") ? { permissions_mode: "GRANULAR", operations: { "hr.view_people_dashboard": true } }
      : path.endsWith("/people-dashboard") ? {
        dimension, period: { date_from: "2026-11-01", date_to: "2026-11-25", available_until: "2026-11-25", timezone: "Asia/Shanghai" },
        cards: { active: card, hire: card, leave: card }, computed_at: "2026-11-25T10:00:00+08:00",
        source_field_status: {}, issues: [], trend: [],
        structure: [{ key: `${dimension}:1`, label: dimension === "position" ? job : "测试部门", people_count: 1, ratio: 1, state: "VALID" }],
      } : path.endsWith("/people-dashboard/details") ? { count: 1, people_count: 1, items: [{
        person_id: 1, employee_no: employeeNo, name: "合成成员", event_type: "ACTIVE", business_date: "2026-11-25", period: "2026-11",
        department_id: 1, department_name: "测试部门", position_id: 1, position_name: job,
        source_id: 1, source_type: "ASSIGNMENT", attribution: "ASSIGNMENT", validity: "VALID",
      }] } : { count: 0, items: [] };
    await route.fulfill({ json });
  });
  await page.goto("/?tab=people");
  await page.getByRole("region", { name: "人员结构" }).getByText("岗位", { exact: true }).click();
  const chart = page.getByRole("region", { name: "岗位占比" }).locator(".operating-chart");
  await expect(chart.locator("svg path").first()).toBeVisible();
  const { width, height } = (await chart.boundingBox())!;
  const radius = Math.min(width, height) * 0.33;
  const tip = page.locator("body > .people-dashboard-tooltip:visible").filter({ hasText: job });
  for (const [dx, dy] of [[-1, 0], [1, 0], [0, 1]]) {
    await chart.hover({ position: { x: width / 2 + dx * radius, y: height / 2 + dy * radius } });
    await expect(tip).toContainText(`${job}：1 人（100%）`);
    await expect.poll(() => tip.evaluate(node => {
      const rect = node.getBoundingClientRect();
      return rect.left >= 0 && rect.right <= window.innerWidth && node.scrollWidth <= node.clientWidth + 1;
    })).toBe(true);
  }
  await page.getByRole("button", { name: "查看在职明细" }).click();
  const cell = page.getByRole("cell", { name: employeeNo, exact: true });
  await expect(cell).toBeVisible();
  expect(await cell.evaluate(node => {
    const range = document.createRange();
    range.selectNodeContents(node);
    return range.getClientRects().length === 1 && node.scrollWidth <= node.clientWidth + 1;
  })).toBe(true);
});
