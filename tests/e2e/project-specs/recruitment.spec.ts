import { expect, test } from "@playwright/test";
for (const width of [1440, 390]) {
  test(`recruitment review and reassignment at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    const errors: string[] = [], unexpected: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    let status = "PENDING_REVIEW", assignment = 0;
    const writes: Record<string, unknown>[] = [];
    const record = () => ({ id: 4, version: 1, status, source: "PROJECT", applicant_id: 2, applicant_name: "测试经理", department_name: "开发部", ownership_name: "招聘验收项目", position_name: "标注员", headcount: 3, deadline: "2099-12-31", submitted_at: "2026-11-11T09:00:00+08:00", latest_submitted_at: "2026-11-11T09:00:00+08:00", form: { headcount: 3, priority: "常规招聘", work_location_ids: [1] }, snapshot: { work_locations: [{ id: 1, name: "线上" }] }, rejection_reason: "", hr_person_id: assignment ? 9 : null, hr_name: assignment ? "招聘HR" : "", assignment_version: assignment, ended_at: null, end_reason: "", external_record_id: "", external_number: "", capabilities: { can_review: status === "PENDING_REVIEW", can_assign: status === "PENDING_ASSIGNMENT", can_reassign: status === "ACTIVE" }, events: [], revisions: [], deliveries: [] });
    await page.route("**/api/**", async route => {
      const req = route.request(), path = new URL(req.url()).pathname; if (!path.startsWith("/api/")) return route.continue();
      if (req.method() === "GET" && path.endsWith("/options")) return route.fulfill({ json: { hr_people: [{ id: 9, name: "招聘HR" }], capabilities: {} } });
      if (req.method() === "GET" && path.endsWith("/4")) return route.fulfill({ json: record() });
      if (req.method() === "POST") {
        const body = req.postDataJSON() as Record<string, unknown>; writes.push(body);
        if (path.endsWith("/review")) { expect(body.version).toBe(1); status = "PENDING_ASSIGNMENT"; return route.fulfill({ json: record() }); }
        if (path.endsWith("/assign")) { status = "ACTIVE"; assignment = 1; return route.fulfill({ json: { batch_id: 1, results: [{ id: 4, success: true, request: record() }] } }); }
        if (path.endsWith("/reassign")) { expect(body.assignment_version).toBe(1); assignment = 2; return route.fulfill({ json: record() }); }
      }
      unexpected.push(path); return route.fulfill({ status: 500, json: { detail: "禁止未声明的API" } });
    });
    await page.goto("/test/browser/recruitment.html");
    await expect(page.getByText("招聘验收项目", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "审批通过", exact: true }).click();
    await page.getByRole("button", { name: "分配HR", exact: true }).click();
    await page.getByRole("dialog").getByRole("combobox").click();
    await page.locator(".ant-select-dropdown:visible").getByText("招聘HR", { exact: true }).click();
    await page.getByRole("button", { name: "保存分配", exact: true }).click();
    await page.getByRole("button", { name: /完\s*成/ }).click();
    await page.getByRole("button", { name: "更换HR", exact: true }).click();
    await page.getByRole("dialog").getByRole("combobox").click();
    await page.locator(".ant-select-dropdown:visible").getByText("招聘HR", { exact: true }).click();
    await page.getByRole("button", { name: "保存分配", exact: true }).click();
    await expect(page.getByText("请填写更换原因", { exact: true })).toBeVisible();
    await page.getByLabel("更换原因").fill("工作交接");
    await page.getByRole("button", { name: "保存分配", exact: true }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(writes).toHaveLength(3);
    expect(errors).toEqual([]); expect(unexpected).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await page.screenshot({ path: info.outputPath(`recruitment-${width}.png`), fullPage: true });
  });
}
