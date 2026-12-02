import { expect, test } from "@playwright/test";

for (const width of [1440, 390]) {
  test(`project recruitment tab submit and progress at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    const errors: string[] = [], unexpected: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    let saved = false, status = "PENDING_REVIEW", form: Record<string, unknown> = {};
    let listReads = 0;
    const record = () => ({ id: 4, version: 1, status, source: "PROJECT", applicant_name: "测试经理", department_name: "开发部", ownership_name: "招聘验收项目", position_name: "标注员", headcount: 3, deadline: "2099-12-31", submitted_at: "2026-11-12T09:00:00+08:00", form, snapshot: {}, hr_name: status === "ACTIVE" ? "招聘HR" : "", capabilities: { can_review: status === "PENDING_REVIEW", can_assign: status === "PENDING_ASSIGNMENT" }, events: [{ id: 1, action: "SUBMITTED", actor_name: "测试经理", created_at: "2026-11-12T09:00:00+08:00", details: {}, version: 1 }], revisions: [], deliveries: [] });
    const fixed = Object.fromEntries(["capability_direction", "priority", "employment_types", "currently_employed", "majors", "institution_levels", "keywords", "gender", "job_hopping", "education", "experience"].map(key => [key, ["不限"]]));
    await page.route("**/api/**", async route => {
      const req = route.request(), url = new URL(req.url()), path = url.pathname;
      if (!path.startsWith("/api/")) return route.continue();
      if (req.method() === "GET" && path.endsWith("/options")) return route.fulfill({ json: { applicant_id: 1, applicant_name: "测试经理", department_id: 2, department_name: "开发部", positions: [{ id: 8, name: "标注员" }], ownerships: [{ type: "PROJECT", id: 12, name: "招聘验收项目" }], work_locations: [{ id: 1, name: "线上" }], hr_people: [{ id: 9, name: "招聘HR" }], reviewers: [], fixed_options: fixed, conditional_fields: [], required_conditional_fields: [], capabilities: { can_submit: true } } });
      if (req.method() === "GET" && path === "/api/v1/hr/recruitment-requests") {
        expect(url.searchParams.get("project_id")).toBe("12"); listReads++;
        return route.fulfill({ json: { items: saved ? [record()] : [], total: saved ? 1 : 0 } });
      }
      if (req.method() === "GET" && path.endsWith("/4")) {
        expect(url.searchParams.get("project_id")).toBe("12");
        return route.fulfill({ json: record() });
      }
      if (req.method() === "POST" && path === "/api/v1/hr/recruitment-requests") {
        const body = req.postDataJSON();
        expect(body.context_project_id).toBe(12); expect(body.source).toBe("PROJECT");
        expect(body.form.ownership_type).toBe("PROJECT"); expect(body.form.ownership_id).toBe(12);
        form = body.form; saved = true; return route.fulfill({ json: record() });
      }
      if (req.method() === "POST" && path.endsWith("/review")) { status = "PENDING_ASSIGNMENT"; return route.fulfill({ json: record() }); }
      if (req.method() === "POST" && path.endsWith("/assign")) { status = "ACTIVE"; return route.fulfill({ json: { batch_id: 1, results: [{ id: 4, success: true, request: record() }] } }); }
      unexpected.push(path); return route.fulfill({ status: 500, json: { detail: "未声明的API" } });
    });
    await page.goto("/test/browser/recruitment.html?project=12");
    await expect(page.getByRole("tab", { name: "基本信息", exact: true })).toBeVisible();
    expect(listReads).toBe(0);
    await page.getByRole("tab", { name: "招聘", exact: true }).click();
    await page.getByRole("button", { name: "发起提报", exact: true }).click();
    const modal = page.getByRole("dialog");
    await expect(modal.getByLabel("需求归属")).toHaveValue("招聘验收项目");
    await expect(modal.getByLabel("需求归属")).toHaveAttribute("readonly");
    for (const label of ["工作地点", "岗位", "能力方向", "申请优先级", "用工类型", "是否在职", "专业", "院校层次", "关键词", "性别", "跳槽频率", "学历要求", "经验要求"]) {
      const select = modal.getByLabel(label, { exact: true });
      await select.click();
      await select.press("ArrowDown");
      await select.press("Enter");
      await modal.getByLabel("需求归属").focus();
    }
    await modal.getByLabel("人数", { exact: true }).fill("3");
    await modal.getByLabel("年龄", { exact: true }).fill("不限");
    for (const [label, value] of [["最早入项时间", "2099-12-01"], ["截止入项时间", "2099-12-31"]]) {
      await modal.getByLabel(label, { exact: true }).fill(value); await page.keyboard.press("Tab");
    }
    await modal.getByRole("button", { name: "提交招聘提报", exact: true }).click();
    await expect(page.getByRole("tab", { name: "招聘内容", selected: true })).toBeVisible();
    await page.getByRole("button", { name: "审批通过", exact: true }).click();
    await page.getByRole("button", { name: "分配HR", exact: true }).click();
    const assign = page.getByRole("dialog", { name: "分配对接招聘HR" });
    await assign.getByRole("combobox").click();
    await page.locator(".ant-select-dropdown:visible").getByText("招聘HR", { exact: true }).click();
    await assign.getByRole("button", { name: "保存分配" }).click();
    await assign.getByRole("button", { name: /完\s*成/ }).click();
    const detail = page.getByRole("dialog", { name: "招聘提报 #4" });
    await expect(detail.getByText("招聘中", { exact: true })).toBeVisible();
    await detail.getByRole("tab", { name: "招聘进度" }).click();
    await detail.getByRole("tab", { name: "招聘内容" }).click();
    const navigation = detail.getByRole("tablist");
    const before = await navigation.boundingBox();
    const scrollTop = await detail.getByRole("tabpanel").evaluate(panel => {
      panel.scrollTop = panel.scrollHeight;
      return panel.scrollTop;
    });
    expect(scrollTop).toBeGreaterThan(0);
    expect(await navigation.boundingBox()).toEqual(before);
    await page.screenshot({ path: info.outputPath(`project-recruitment-${width}.png`), fullPage: true });
    await detail.locator(".ant-modal-close").click();
    await expect(page.getByRole("region", { name: "项目招聘" }).getByText("招聘中", { exact: true })).toBeVisible();
    expect(listReads).toBeGreaterThanOrEqual(3);
    expect(errors).toEqual([]); expect(unexpected).toEqual([]);
  });
}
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
    await expect(page.getByRole("heading", { name: "标注员", exact: true })).toBeVisible();
    const summary = page.getByRole("region", { name: "招聘概况" });
    await expect(summary.getByText("3 人", { exact: true })).toBeVisible();
    await expect(summary.getByText("招聘验收项目", { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "用工安排" }).getByText("线上", { exact: true })).toBeVisible();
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
