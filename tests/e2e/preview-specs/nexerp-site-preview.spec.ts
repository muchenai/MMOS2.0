import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

test.use({ viewport: { width: 1440, height: 900 } });

const landings = [
  ["/", "工作台", [], null, "待业务开发"],
  ["/requirements", "需求列表", ["项目中心"], null, "合成视觉需求"],
  ["/projects", "项目主库", ["项目中心"], null, "多语种客服语音质量评估"],
  ["/applications", "立项申请", ["项目中心", "项目管理"], null, "合成立项申请"],
  ["/trials", "试标管理", ["项目中心", "项目管理"], null, "合成试标项目"],
  ["/quotations", "报价管理", ["项目中心", "项目管理"], null, "合成报价项目"],
  ["/output-attendance", "产出出勤", ["项目中心", "项目管理"], null, "合成产出项目"],
  ["/acceptances", "验收管理", ["项目中心", "项目管理"], null, "暂无数据"],
  ["/project-group-settings", "项目配置", ["项目中心"], "项目配置", "暂无已验证的同步配置"],
  ["/finance/customers", "客户管理", [], "客户管理", "合成客户"],
  ["/invoices", "开票", ["财务", "开票与回款"], null, "SYNTH-INV-002"],
  ["/receipts", "回款", ["财务", "开票与回款"], null, "SYNTH-RCP-003"],
  ["/people", "人员主库", ["人事管理"], "人员主库", "合成人员"],
  ["/hr-approvals/types/OUTING_REQUEST", "外出申请", ["人事管理", "人事审批"], "外出申请", "审批记录待接入"],
  ["/hr-approvals/types/PERSONAL_INFO_CHANGE", "主库个人信息变更申请/提交", ["人事管理", "人事审批"], "主库个人信息变更申请/提交", "接入暂缓"],
  ["/hr-approvals/types/PROBATION_CONVERSION", "转正申请", ["人事管理", "人事审批"], "转正申请", "暂无符合条件的审批记录"],
  ["/hr-approvals/types/POSITION_TRANSFER", "岗位变动申请", ["人事管理", "人事审批"], "岗位变动申请", "暂无符合条件的审批记录"],
  ["/hr-approvals/types/RESIGNATION", "离职申请", ["人事管理", "人事审批"], "离职申请", "暂无符合条件的审批记录"],
  ["/directory-sync", "飞书同步中心", ["人事管理"], "飞书同步中心", "尚无已核实的同步配置"],
  ["/organization", "组织与职位维护", ["组织管理"], "组织与职位维护", "合成数据部"],
  ["/account", "我的账号", ["账号与系统"], "我的账号", "SAMPLE001"],
  ["/audit", "安全审计", ["账号与系统"], "安全审计", "合成预览管理员"],
  ["/permissions", "权限管理", ["账号与系统"], "权限管理", "合成预览权限配置"],
  ["/system", "系统说明", ["账号与系统"], "系统说明", "为单人开发收敛的企业经营管理 ERP"],
] as const;

for (const [path, label, ancestors, heading, content] of landings) {
  test(`primary navigation ${path} loads supported content`, async ({ page }) => {
    const failures: string[] = [];
    page.on("pageerror", error => failures.push(error.message));
    page.on("response", response => {
      if (response.url().includes("/api/") && !response.ok()) failures.push(`${response.status()} ${response.url()}`);
    });
    await page.goto("/");
    const nav = page.getByRole("navigation", { name: "主要导航", exact: true });
    for (const name of ancestors) await nav.getByRole("menuitem", { name, exact: true }).click();
    await nav.getByRole("menuitem", { name: label, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`${path.replaceAll("/", "\\/")}$`));
    if (path === "/invoices") {
      await expect(page.getByRole("tab", { name: "开票事项" })).toHaveAttribute("aria-selected", "true");
      await page.getByRole("tab", { name: "历史开票" }).click();
    }
    await expect(page.locator("#main-content")).toContainText(content);
    if (heading) {
      await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    } else {
      await expect(page.getByRole("navigation", { name: "当前位置" }).getByText(label, { exact: true })).toBeVisible();
      await expect(page.getByRole("heading", { name: label, exact: true })).toHaveCount(0);
    }
    expect(failures).toEqual([]);
    if (["/trials", "/organization", "/receipts"].includes(path)) {
      const screenshots = resolve(import.meta.dirname, "../../../scratch/nexerp-rollout/task2");
      await mkdir(screenshots, { recursive: true });
      await page.screenshot({ path: resolve(screenshots, `${label}-1440.png`), fullPage: true });
    }
  });
}

// Real preview HTTP only: never intercept requests in this suite.
test("trial landing page renders its fixed synthetic record", async ({ page, request }) => {
  expect((await request.get("/api/v1/annotation-projects/trials")).status()).toBe(200);
  await page.goto("/trials");
  await expect(page.getByRole("searchbox", { name: "搜索试标" })).toBeVisible();
  await expect(page.getByRole("table").getByText("合成试标项目", { exact: true })).toBeVisible();
});

test("acceptance creation stays accessible after the filters on desktop and mobile", async ({ page }) => {
  await page.goto("/acceptances");
  const toolbar = page.getByRole("search", { name: "验收管理筛选" });
  const create = toolbar.getByRole("button", { name: "发起验收" });
  await expect(create).toBeVisible();
  const bounds = await toolbar.boundingBox();
  const buttonBounds = await create.boundingBox();
  const searchBounds = await toolbar.getByRole("searchbox").boundingBox();
  expect(Math.abs(searchBounds!.y + searchBounds!.height / 2 - buttonBounds!.y - buttonBounds!.height / 2)).toBeLessThan(2);
  expect(bounds!.x + bounds!.width - buttonBounds!.x - buttonBounds!.width).toBeLessThanOrEqual(20);

  await page.setViewportSize({ width: 390, height: 844 });
  await create.click();
  await expect(page.getByRole("dialog").getByRole("combobox", { name: "项目" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

for (const [path, heading] of [
  ["/requirements/31", "合成视觉需求"], ["/applications/9", "合成立项申请"],
  ["/trials/12", "试标详情"], ["/quotations/12", "项目报价"],
  ["/projects/12", "多语种客服语音质量评估"],
] as const) {
  test(`representative detail ${path} uses actual synthetic HTTP`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("response", response => {
      if (response.url().includes("/api/") && !response.ok()) errors.push(`${response.status()} ${response.url()}`);
    });
    await page.goto(path);
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    if (path === "/requirements/31") {
      await page.getByRole("button", { name: "编辑需求", exact: true }).click();
      await expect(page.getByRole("textbox", { name: /需求名称/ })).toHaveValue("合成视觉需求");
      await page.getByRole("button", { name: "取消编辑", exact: true }).click();
    }
    expect(errors).toEqual([]);
  });
}

test("account settings and todo header preserve original surfaces", async ({ page }) => {
  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "我的设置", exact: true })).toBeVisible();
  await expect(page.getByText("暂无可配置的个人设置", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "待办，2 项待处理", exact: true }).click();
  await expect(page.getByRole("heading", { name: "待办中心", exact: true })).toBeVisible();
  await expect(page.getByRole("table")).toContainText("多语种客服语音质量评估");
});
