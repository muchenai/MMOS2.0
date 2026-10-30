import { expect, test } from "@playwright/test";

for (const width of [1440, 390]) {
  test(`external profile read-only and explicit verification (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    let writes = 0;
    let person = {
      id: 101, subject_code: "EXT0000000101", display_name: "外部测试甲", identity_status: "UNVERIFIED", version: 1,
      can_manage: true, first_work_date: "2026-10-01", last_work_date: "2026-10-20",
      projects: [{ project_id: 7, project_code: "TEST-EXT-007", project_name: "外部参与测试项目" }],
      sources: [{ id: 11, project_id: 7, project_code: "TEST-EXT-007", project_name: "外部参与测试项目", logical_source_id: "synthetic-source", source_name: "外部测试甲", version: 1 }],
      facts: [{ id: 31, project_id: 7, project_code: "TEST-EXT-007", project_name: "外部参与测试项目", work_date: "2026-10-20", work_type: "标注", source_record_key: "synthetic-row" }],
      fact_count: 1,
    };
    await page.route("**/api/v1/**", async route => {
      const path = new URL(route.request().url()).pathname;
      if (route.request().method() === "POST") {
        expect(path).toBe("/api/v1/annotation-projects/external-people/101/verify");
        expect(route.request().postDataJSON()).toEqual({ version: 1, reason: "已核对源表记录" });
        writes++;
        person = { ...person, identity_status: "VERIFIED", version: 2 };
        return route.fulfill({ json: person });
      }
      if (path.endsWith("/external-people")) return route.fulfill({ json: { count: 1, items: [person] } });
      if (path.endsWith("/101/facts")) return route.fulfill({ json: { count: 1, items: person.facts } });
      if (path.endsWith("/101")) return route.fulfill({ json: person });
      return route.fulfill({ status: 404, json: { detail: "Unexpected test request" } });
    });
    await page.goto("/src/test/browser/external-people.html");
    await page.getByRole("button", { name: "EXT0000000101", exact: true }).click();
    await expect(page.getByRole("heading", { name: "外部测试甲", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "核实身份", exact: true })).toHaveCount(0);
    expect(writes).toBe(0);
    await page.goto("/src/test/browser/external-people.html?manage=1");
    await page.getByRole("button", { name: "EXT0000000101", exact: true }).click();
    await page.getByRole("button", { name: "核实身份", exact: true }).click();
    const confirm = page.getByRole("button", { name: "确认核实", exact: true });
    await expect(confirm).toBeDisabled();
    await page.getByLabel("操作原因", { exact: true }).fill("已核对源表记录");
    await confirm.click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByText("已核实", { exact: true })).toBeVisible();
    expect(writes).toBe(1);
    await expect(page.getByRole("region", { name: "产出参与历史" }).getByRole("cell", { name: "TEST-EXT-007 外部参与测试项目", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: `../../scratch/external-personnel-${width}.png`, fullPage: true, animations: "disabled" });
  });
}
