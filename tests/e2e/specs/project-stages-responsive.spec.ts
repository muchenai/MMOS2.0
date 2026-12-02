import { expect, test, type Page } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";
import { quotationFixture } from "../../../apps/web-admin/src/test/quotationFixture";
import type { Schema } from "../../../apps/web-admin/src/features/projects/api";

async function mockProject(page: Page, flowRevision: 1 | 7, longName = false) {
  const control = await pearlBlueApi(page);
  let startupReads = 0;
  const name = longName ? "跨区域多语种数据采集与评估项目".repeat(10) : "阶段布局验证";
  const project = { ...projectFixture, project_id: 12, project_name: name, flow_revision: flowRevision,
    status: "OPERATING" as const, can_view_history: false, can_view_trial: false, can_view_acceptance: false };
  const startup: Schema["ProjectStartupOut"] = {
    project_id: 12, project_version: project.version, project_status: project.status, flow_revision: flowRevision,
    first_started_at: "2026-10-22T01:00:00Z", links: {}, missing_conditions: [],
    progression_status: "COMPLETE", can_submit: false, can_retry: false,
  };
  const quotation: Schema["QuotationContext"] = {
    flow_revision: flowRevision, project_id: 12, commercial_workflow_version: 2, requires_signing_confirmation: false,
    eligible: true, blocked_reason: "", source: { ...quotationFixture.source, project_name: name, project_code: project.project_code },
    latest_quote: null, history: [], pricing_methods: ["包时", "包天", "包月", "计件"],
    capabilities: { ...quotationFixture.capabilities, can_review: false },
  };
  const responses: Record<string, unknown> = {
    "/api/v1/annotation-projects/capabilities": { ...legacyCapabilities, flow_revision: flowRevision,
      permissions_mode: "GRANULAR", can_view_projects: true,
      operations: { "annotation.view_project": true, "annotation.view_quotation": true } },
    "/api/v1/annotation-projects/projects/12": project,
    "/api/v1/annotation-projects/projects/12/quotation-context": quotation,
    "/api/v1/annotation-projects/projects/12/startup": startup,
    "/api/v1/annotation-projects/projects/12/incentive-plans": { total: 0, items: [] },
  };
  // Fall back to the fixture's deny-by-default handler; never reach business APIs.
  await page.route("**/api/**", route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/startup")) startupReads++;
    return request.method() === "GET" && path in responses
      ? route.fulfill({ json: responses[path] }) : route.fallback();
  });
  await page.goto("/projects/12");
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "项目资料", exact: true })).toHaveCount(0);
  expect(startupReads).toBe(0);
  return { ...control, name, startupReads: () => startupReads };
}

async function assertStagesFit(page: Page, vertical: boolean) {
  const flow = page.getByRole("navigation", { name: "项目状态节点" });
  await expect(flow.locator(".pd-stage")).toHaveCount(7);
  await expect.poll(() => flow.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  const geometry = await flow.evaluate(el => {
    const bounds = (node: Element) => {
      const { left, right, top, bottom } = node.getBoundingClientRect();
      return { left, right, top, bottom };
    };
    return {
      flow: bounds(el), card: bounds(el.closest(".pd-hero")!),
      labels: [...el.querySelectorAll(".pd-stage")].map(node => {
        const label = node.querySelector("button > span, .pd-stage-body > span")!;
        return { ...bounds(label), clipped: label.scrollWidth > label.clientWidth + 1 };
      }),
    };
  });
  for (const box of geometry.labels) {
    for (const container of [geometry.flow, geometry.card]) {
      expect(box.left).toBeGreaterThanOrEqual(container.left - 1);
      expect(box.right).toBeLessThanOrEqual(container.right + 1);
      expect(box.top).toBeGreaterThanOrEqual(container.top - 1);
      expect(box.bottom).toBeLessThanOrEqual(container.bottom + 1);
    }
    expect(box.clipped).toBe(false);
  }
  if (vertical) expect(geometry.labels[6].top).toBeGreaterThan(geometry.labels[0].top + 150);
  else expect(Math.abs(geometry.labels[6].top - geometry.labels[0].top)).toBeLessThan(2);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  return flow;
}

async function assertNavigation(page: Page) {
  const flow = page.getByRole("navigation", { name: "项目状态节点" });
  for (const label of ["立项申请", "试标", "验收", "开票与回款"]) {
    await expect(flow.getByRole("button", { name: new RegExp(`^${label}：`) })).toHaveCount(0);
    await expect(flow.getByLabel(`${label}：无查看权限`, { exact: true })).toHaveAttribute("tabindex", "0");
  }
  const denied = flow.getByLabel("立项申请：无查看权限", { exact: true });
  await denied.click();
  await expect(page).toHaveURL(/\/projects\/12$/);
  await denied.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/projects\/12$/);
  // Mouse and keyboard must both reach a fully mocked, authorized destination.
  await flow.getByRole("button", { name: /^报价：/ }).click();
  await expect(page).toHaveURL(/\/quotations\/12$/);
  await expect(page.getByText("暂无报价内容", { exact: true })).toBeVisible();
  await page.goBack();
  const quote = flow.getByRole("button", { name: /^报价：/ });
  await expect(quote).toBeVisible();
  await quote.focus();
  await expect(quote).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/quotations\/12$/);
  await expect(page.getByText("暂无报价内容", { exact: true })).toBeVisible();
}

for (const flowRevision of [1, 7] as const) {
  for (const [width, longName] of [[1920, false], [1440, true], [900, false], [390, true]] as const) {
    test(`revision ${flowRevision} stages fit at ${width}px with long name ${longName}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 1000 });
      const control = await mockProject(page, flowRevision, longName);
      const flow = await assertStagesFit(page, width === 390);
      const title = await page.getByRole("heading", { name: control.name, exact: true }).boundingBox();
      const flowBox = await flow.boundingBox();
      expect(flowBox!.y).toBeGreaterThan(title!.y + title!.height);
      if (width >= 900) expect(flowBox!.width).toBe(420);
      if (width >= 1440) {
        const card = await page.locator(".pd-hero-identity").boundingBox();
        expect(flowBox!.width).toBeLessThan(card!.width);
      }
      await page.screenshot({ path: test.info().outputPath(`stages-v${flowRevision}-${width}.png`), fullPage: true });
      const documents = page.getByRole("tab", { name: /文档与附件$/ });
      await documents.focus();
      await page.keyboard.press("Enter");
      await expect(documents).toHaveAttribute("aria-selected", "true");
      const materials = page.getByRole("region", { name: "项目资料", exact: true });
      await expect(materials.getByText("尚未填写管理文档", { exact: true })).toBeVisible();
      expect(control.startupReads()).toBeGreaterThan(0);
      if (flowRevision === 7 && width === 1920) await page.screenshot({ path: test.info().outputPath("startup-documents.png"), fullPage: true, animations: "disabled" });
      const startupReads = control.startupReads();
      await page.getByRole("tab", { name: "基本信息", exact: true }).focus();
      await page.keyboard.press("Enter");
      await expect(materials).toBeHidden();
      expect(control.startupReads()).toBe(startupReads);
      await assertNavigation(page);
      expect(control.unexpected).toEqual([]);
      expect(control.errors).toEqual([]);
    });
  }

  for (const containerWidth of [419, 420, 421]) {
    test(`revision ${flowRevision} stages reflow at actual container width ${containerWidth}px`, async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 1000 });
      const control = await mockProject(page, flowRevision);
      // The container query measures the content box of .pd-hero-identity, inside the card's own padding.
      const extraWidth = await page.locator(".pd-hero").evaluate(el => {
        const horizontal = (node: Element) => {
          const style = getComputedStyle(node);
          return parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)
            + parseFloat(style.borderLeftWidth) + parseFloat(style.borderRightWidth);
        };
        return horizontal(el) + horizontal(el.querySelector(".pd-hero-identity")!);
      });
      // Constrain the real card; the viewport stays wide to exercise the container query.
      await page.addStyleTag({ content: `.pd-hero { box-sizing: border-box; width: ${containerWidth + extraWidth}px; max-width: 100%; }` });
      await expect.poll(() => page.locator(".pd-hero-identity").evaluate(el => {
        const style = getComputedStyle(el);
        return el.getBoundingClientRect().width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
          - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth);
      })).toBe(containerWidth);
      const flow = await assertStagesFit(page, containerWidth <= 419);
      if (containerWidth >= 420) expect((await flow.boundingBox())!.width).toBe(420);
      expect(control.unexpected).toEqual([]);
      expect(control.errors).toEqual([]);
    });
  }
}
