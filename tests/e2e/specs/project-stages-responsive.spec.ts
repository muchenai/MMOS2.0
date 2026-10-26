import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { projectFixture } from "../../../apps/web-admin/src/test/fixtures";

for (const [width, longName] of [[1920, false], [1440, true], [900, false], [390, true]] as const) {
  test(`all project stages fit at ${width}px with long name ${longName}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await pearlBlueApi(page);
    const name = longName ? "跨区域多语种数据采集与评估项目".repeat(10) : "阶段布局验证";
    await page.route("**/api/v1/annotation-projects/projects/12", route => route.fulfill({ json: { ...projectFixture, project_id: 12, project_name: name, status: "OPERATING", can_view_history: false, can_view_trial: false, can_view_acceptance: false } }));
    await page.goto("/projects/12");
    const flow = page.getByRole("navigation", { name: "项目状态节点" });
    await expect(flow.locator(".pd-stage")).toHaveCount(7);
    await expect.poll(() => flow.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
    const boxes = await flow.locator(".pd-stage").evaluateAll(nodes => nodes.map(node => {
      const label = node.querySelector("button > span, .pd-stage-body > span")!;
      const box = label.getBoundingClientRect();
      return { left: box.left, right: box.right, top: box.top, clipped: label.scrollWidth > label.clientWidth + 1 };
    }));
    for (const box of boxes) { expect(box.left).toBeGreaterThanOrEqual(0); expect(box.right).toBeLessThanOrEqual(width); expect(box.clipped).toBe(false); }
    const title = await page.getByRole("heading", { name, exact: true }).boundingBox();
    const flowBox = await flow.boundingBox();
    if (longName || width === 900) expect(flowBox!.y).toBeGreaterThan(title!.y + title!.height);
    if (width === 1920) expect(flowBox!.y).toBeLessThan(title!.y + title!.height);
    if (width === 390) expect(boxes[6].top).toBeGreaterThan(boxes[0].top + 150);
    else expect(Math.abs(boxes[6].top - boxes[0].top)).toBeLessThan(2);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`stages-${width}.png`), fullPage: true });
    await expect(flow.getByRole("button", { name: /立项申请/ })).toHaveCount(0);
    await flow.getByRole("button", { name: /^报价/ }).click();
    await expect(page).toHaveURL(/\/quotations\/12$/);
  });
}
