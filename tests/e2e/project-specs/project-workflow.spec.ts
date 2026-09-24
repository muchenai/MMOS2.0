import { readFileSync } from "node:fs";
import {
  expect,
  test,
  type Browser,
  type BrowserContext,
  type Page,
} from "@playwright/test";
import type { components } from "../../../packages/api-client/src";

const base = "/api/v1/annotation-projects/";
type Role = "admin" | "pmo" | "pm1" | "pm2" | "outsider";
type Schema = components["schemas"];
const identities = JSON.parse(
  readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"),
);

async function asRole(browser: Browser, role: Role) {
  const context = await browser.newContext({
    storageState: identities[role].storage,
  });
  // All business responses come from Django; reject accidental external traffic.
  await context.route("**/*", (route) => {
    const url = new URL(route.request().url());
    return url.hostname === "127.0.0.1" ? route.continue() : route.abort();
  });
  return { context, page: await context.newPage() };
}

async function choose(page: Page, label: string, text: string) {
  await page.getByLabel(label, { exact: true }).click();
  await page
    .locator(".ant-select-dropdown:visible .ant-select-item-option-content")
    .filter({ hasText: text })
    .click();
}

function routeId(page: Page) {
  return Number(new URL(page.url()).pathname.split("/").pop());
}

async function csrfHeaders(context: BrowserContext) {
  const csrf = (await context.cookies()).find(
    (cookie) => cookie.name === "erp_csrftoken",
  );
  expect(
    csrf,
    "the real session endpoint must issue a CSRF cookie",
  ).toBeDefined();
  return { "X-CSRFToken": csrf!.value, Origin: "http://127.0.0.1:4175" };
}

async function projectList(
  context: BrowserContext,
): Promise<Schema["ProjectPage"]> {
  const response = await context.request.get(`${base}projects`);
  expect(response.status()).toBe(200);
  return response.json();
}

test("real intake, review and trial closure preserve PM scope, CSRF and immutable history", async ({
  browser,
}, info) => {
  test.setTimeout(180_000);
  const admin = await asRole(browser, "admin");
  const pmo = await asRole(browser, "pmo");
  const pm1 = await asRole(browser, "pm1");
  const pm2 = await asRole(browser, "pm2");
  const outsider = await asRole(browser, "outsider");
  try {
    // Customer administration is deliberately separate from the PMO role.
    await admin.page.goto("/customers");
    await admin.page
      .getByRole("button", { name: "新建客户", exact: true })
      .click();
    await expect(admin.page.getByLabel("客户编码", { exact: true })).toBeDisabled();
    await expect(
      admin.page.getByLabel("项目编号前缀", { exact: true }),
    ).toBeDisabled();
    await admin.page
      .getByLabel("客户名称", { exact: true })
      .fill("合成验收客户");
    await admin.page
      .getByRole("button", { name: "保存客户", exact: true })
      .click();
    await expect(
      admin.page.getByRole("cell", { name: "合成验收客户", exact: true }),
    ).toBeVisible();
    const projectPrefix = (
      await admin.page.getByRole("cell", { name: /^C\d{4,}$/ }).innerText()
    ).trim();

    async function createRequirement(name: string, submit: boolean) {
      await pmo.page.goto("/requirements/new");
      await choose(pmo.page, "客户", "合成验收客户");
      await pmo.page.getByLabel("需求名称", { exact: true }).fill(name);
      await pmo.page.getByLabel("业务类型", { exact: true }).fill("文本标注");
      await pmo.page
        .getByLabel("计价方式", { exact: true })
        .fill("按有效条目计价");
      await pmo.page
        .getByLabel("密级标记", { exact: true })
        .fill("内部合成数据");
      await pmo.page.getByLabel("需求人数", { exact: true }).fill("3");
      await pmo.page
        .getByRole("button", { name: "创建需求", exact: true })
        .click();
      await expect(pmo.page).toHaveURL(/\/requirements\/\d+$/);
      const id = routeId(pmo.page);
      if (submit) {
        const submitted = pmo.page.waitForResponse(
          (response) =>
            response.url().endsWith(`/requirements/${id}/submit`) &&
            response.request().method() === "POST",
        );
        await pmo.page
          .getByRole("button", { name: "提交校验", exact: true })
          .click();
        expect((await submitted).status()).toBe(200);
        await expect(
          pmo.page.getByRole("button", { name: "提交校验", exact: true }),
        ).toHaveCount(0);
      }
      const response = await pmo.context.request.get(
        `${base}requirements/${id}`,
      );
      expect(response.status()).toBe(200);
      const requirement: Schema["RequirementOut"] = await response.json();
      expect(requirement.status).toBe(submit ? "AVAILABLE" : "ACTIVE");
      return requirement;
    }

    async function createApprovedRoot(name: string) {
      const requirement = await createRequirement(`${name}来源需求`, true);
      await pm1.page.goto("/available-requirements");
      await pm1.page
        .getByRole("row")
        .filter({ hasText: requirement.name })
        .getByRole("button", { name: "承接需求", exact: true })
        .click();
      await expect(pm1.page).toHaveURL(/\/applications\/\d+$/);
      const applicationId = routeId(pm1.page);
      await pm1.page
        .getByRole("button", { name: "编辑申请", exact: true })
        .click();
      await pm1.page.getByLabel("项目名称", { exact: true }).fill(name);
      await pm1.page
        .getByLabel("创建用途", { exact: true })
        .fill("真实浏览器集成验收");
      await pm1.page
        .getByRole("button", { name: "保存申请", exact: true })
        .click();
      await expect(
        pm1.page.getByLabel("创建用途", { exact: true }),
      ).toHaveCount(0);
      await pm1.page
        .getByRole("button", { name: "提交审核", exact: true })
        .click();
      await expect(pm1.page.getByText("待审核", { exact: true })).toBeVisible();
      await expect(
        pm1.page.getByRole("button", { name: "通过申请", exact: true }),
      ).toHaveCount(0);
      await pmo.page.goto("/applications");
      await expect(pmo.page.locator("#page-title")).toContainText("立项审核");
      await pmo.page.getByRole("row").filter({ hasText: name }).click();
      await expect(pmo.page).toHaveURL(
        new RegExp(`/applications/${applicationId}$`),
      );
      await pmo.page
        .getByRole("button", { name: "通过申请", exact: true })
        .click();
      const reviewed = pmo.page.waitForResponse(
        (response) =>
          response.url().endsWith(`/applications/${applicationId}/review`) &&
          response.request().method() === "POST",
      );
      await pmo.page
        .getByRole("button", { name: "确认通过", exact: true })
        .click();
      expect((await reviewed).status()).toBe(200);
      await expect(pmo.page.getByText("已通过", { exact: true })).toBeVisible();
      await pmo.page
        .getByRole("button", { name: "查看项目", exact: true })
        .click();
      await expect(pmo.page).toHaveURL(/\/projects\/\d+$/);
      const id = routeId(pmo.page);
      await expect(pmo.page.locator("#page-title")).toContainText(name);
      const response = await pmo.context.request.get(`${base}projects/${id}`);
      expect(response.status()).toBe(200);
      const project: Schema["ProjectOut"] = await response.json();
      expect(project.project_id).toBe(id);
      expect(project.status).toBe("TRIAL");
      expect(project.project_code).toMatch(
        new RegExp(`^${projectPrefix}\\d{8}\\d{4,}$`),
      );
      const application = await pmo.context.request.get(
        `${base}applications/${applicationId}`,
      );
      expect(application.status()).toBe(200);
      expect(await application.json()).toMatchObject({
        status: "APPROVED",
        project_id: id,
        project_code: project.project_code,
      });
      return { ...project, applicationId };
    }

    const root = await createApprovedRoot("合成试标主项目");
    // The child is created while the root is active, before trial closure.
    const legacy = await createRequirement("合成兼容子项目需求", false);
    await pmo.page.goto("/projects/new");
    await expect(
      pmo.page.getByRole("button", { name: "创建子项目", exact: true }),
    ).toBeVisible();
    await expect(pmo.page.getByLabel("父项目", { exact: true })).toBeVisible();
    await choose(pmo.page, "来源需求", legacy.name);
    await pmo.page.getByLabel("用途", { exact: true }).fill("兼容二级项目验收");
    await pmo.page.getByLabel("项目名称", { exact: true }).fill("合成子项目");
    await choose(pmo.page, "项目 PM", "合成PM二");
    await choose(pmo.page, "父项目", root.project_name);
    await pmo.page
      .getByRole("button", { name: "创建子项目", exact: true })
      .click();
    await expect(pmo.page).toHaveURL(/\/projects\/\d+$/);
    const childId = routeId(pmo.page);
    const childResponse = await pmo.context.request.get(
      `${base}projects/${childId}`,
    );
    expect(childResponse.status()).toBe(200);
    const child: Schema["ProjectOut"] = await childResponse.json();
    expect(child.status).toBe("WAITING_TRIAL");
    expect(child.project_code).not.toBe(root.project_code);
    const beforeBypass = await projectList(pmo.context);
    const bypass = await pmo.context.request.post(`${base}projects`, {
      headers: await csrfHeaders(pmo.context),
      data: {
        requirement_id: legacy.id,
        project_name: "不得直建根项目",
        purpose: "验证兼容入口收口",
        pm_id: child.pm_id,
        idempotency_key: "e2e-root-bypass",
      },
    });
    expect(bypass.status()).toBe(409);
    expect(await bypass.json()).toMatchObject({
      detail: "根项目必须通过承接和审核流程创建",
    });
    expect((await projectList(pmo.context)).count).toBe(beforeBypass.count);
    await pm2.page.goto(`/projects/${childId}`);
    await expect(pm2.page.locator("#page-title")).toContainText("合成子项目");
    await expect(
      pm2.page.getByText(`${root.project_code} · ${root.project_name}`, {
        exact: true,
      }),
    ).toBeVisible();
    for (const suffix of ["", "/history", "/trial"]) {
      expect(
        (
          await pm2.context.request.get(
            `${base}projects/${root.project_id}${suffix}`,
          )
        ).status(),
      ).toBe(404);
    }
    expect(
      (await pm1.context.request.get(`${base}projects/${childId}`)).status(),
    ).toBe(404);

    await pm1.page.goto(`/projects/${root.project_id}`);
    await pm1.page
      .getByRole("button", { name: "试标管理", exact: true })
      .click();
    await expect(pm1.page).toHaveURL(
      new RegExp(`/projects/${root.project_id}/trial$`),
    );
    await expect(pm1.page.getByText("试标中", { exact: true })).toBeVisible();
    await pm1.page
      .getByRole("button", { name: "登记失败", exact: true })
      .click();
    await pm1.page
      .getByLabel("失败原因", { exact: true })
      .fill("合成样本未满足验收准确率");
    await pm1.page
      .getByLabel("经验总结", { exact: true })
      .fill("试标前需统一规则口径");
    await pm1.page
      .getByLabel("改进措施", { exact: true })
      .fill("增加双人预检并补充边界样本");
    await pm1.page
      .getByLabel("复盘材料链接", { exact: true })
      .fill("https://example.invalid/trial-review");
    await pm1.page
      .getByRole("button", { name: "提交试标结果", exact: true })
      .click();
    await expect(pm1.page.getByText("待复盘", { exact: true })).toBeVisible();
    await expect(
      pm1.page.getByRole("button", { name: "完成复盘", exact: true }),
    ).toHaveCount(0);
    await expect(
      pm1.page
        .getByRole("region", { name: "结果修订历史" })
        .getByText("首次登记", { exact: true }),
    ).toBeVisible();
    await pmo.page.goto(`/projects/${root.project_id}/trial`);
    await pmo.page
      .getByRole("button", { name: "完成复盘", exact: true })
      .click();
    await pmo.page
      .getByRole("button", { name: "确认完成", exact: true })
      .click();
    await expect(pmo.page.getByText("试标失败", { exact: true })).toBeVisible();
    await expect(
      pmo.page.getByRole("button", { name: "纠正结果", exact: true }),
    ).toHaveCount(0);
    await pmo.page.reload();
    await expect(pmo.page.getByText("试标失败", { exact: true })).toBeVisible();
    await expect(
      pmo.page.getByText("合成样本未满足验收准确率", { exact: true }).first(),
    ).toBeVisible();
    const trialResponse = await pmo.context.request.get(
      `${base}projects/${root.project_id}/trial`,
    );
    expect(trialResponse.status()).toBe(200);
    const trial: Schema["TrialOut"] = await trialResponse.json();
    expect(trial).toMatchObject({
      status: "FAILED",
      result: "FAILURE",
      project_id: root.project_id,
    });
    expect(trial.retrospective_completed_at).not.toBeNull();
    expect(trial.revisions).toHaveLength(1);
    expect(trial.revisions[0]).toMatchObject({
      revision: 1,
      result: "FAILURE",
      is_correction: false,
    });
    const closedProject = await pmo.context.request.get(
      `${base}projects/${root.project_id}`,
    );
    expect(closedProject.status()).toBe(200);
    expect(await closedProject.json()).toMatchObject({
      status: "TRIAL_FAILED",
      project_code: root.project_code,
    });
    const rootHistoryResponse = await pmo.context.request.get(
      `${base}projects/${root.project_id}/history`,
    );
    expect(rootHistoryResponse.status()).toBe(200);
    const rootHistory: Schema["ProjectHistory"] =
      await rootHistoryResponse.json();
    expect(rootHistory.statuses.map((status) => status.to_status)).toEqual([
      "TRIAL",
      "RETROSPECTIVE",
      "TRIAL_FAILED",
    ]);
    expect(rootHistory.application.id).toBe(root.applicationId);
    expect(rootHistory.application.snapshot.project_name).toBe(
      root.project_name,
    );
    expect(rootHistory.operations.map((operation) => operation.action)).toEqual(
      expect.arrayContaining([
        "project.created_from_application",
        "project.trial_result_recorded",
        "project.trial_retrospective_completed",
      ]),
    );
    await pmo.page.screenshot({
      path: info.outputPath("pmo-trial-closed.png"),
      fullPage: true,
    });

    // This reviewed root stays active so reassignment can be tested independently.
    const scoped = await createApprovedRoot("合成权限项目");
    await pm1.page.goto(`/projects/${scoped.project_id}`);
    await expect(pm1.page.locator("#page-title")).toContainText(
      scoped.project_name,
    );
    await pm1.page.reload();
    await expect(pm1.page.locator("#page-title")).toContainText(
      scoped.project_name,
    );
    expect(
      (
        await pm2.context.request.get(`${base}projects/${scoped.project_id}`)
      ).status(),
    ).toBe(404);
    expect(
      (await pm1.context.request.get(`${base}options/people`)).status(),
    ).toBe(403);
    const scopedList = await projectList(pm1.context);
    expect(scopedList.count).toBe(2);
    expect(scopedList.items.map((item) => item.project_id).sort()).toEqual(
      [root.project_id, scoped.project_id].sort(),
    );
    // Actual authenticated writes must enforce both CSRF and field permissions.
    expect(
      (
        await pm1.context.request.patch(
          `${base}projects/${scoped.project_id}`,
          {
            data: {
              version: scoped.version,
              remarks: "missing csrf must not persist",
            },
          },
        )
      ).status(),
    ).toBe(403);
    expect(
      (
        await pm1.context.request.patch(
          `${base}projects/${scoped.project_id}`,
          {
            headers: await csrfHeaders(pm1.context),
            data: { version: scoped.version, project_name: "PM不得修改名称" },
          },
        )
      ).status(),
    ).toBe(403);
    const unchanged = await (
      await pm1.context.request.get(`${base}projects/${scoped.project_id}`)
    ).json();
    expect(unchanged).toMatchObject({
      project_name: scoped.project_name,
      remarks: "",
      version: scoped.version,
    });
    await pm1.page
      .getByRole("button", { name: "编辑项目", exact: true })
      .click();
    await expect(pm1.page.getByLabel("项目名称", { exact: true })).toHaveCount(
      0,
    );
    await expect(
      pm1.page.getByRole("button", { name: "改派 PM", exact: true }),
    ).toHaveCount(0);
    await pm1.page
      .getByLabel("备注", { exact: true })
      .fill("PM一浏览器填写备注");
    await pm1.page
      .getByLabel("管理文档", { exact: true })
      .fill("https://example.invalid/synthetic");
    await pm1.page
      .getByLabel("关键进展", { exact: true })
      .fill("合成试标准备完成");
    await pm1.page
      .getByRole("button", { name: "保存项目", exact: true })
      .click();
    await expect(pm1.page.getByLabel("关键进展", { exact: true })).toHaveCount(
      0,
    );
    await expect(
      pm1.page.getByText("合成试标准备完成", { exact: true }).first(),
    ).toBeVisible();
    await outsider.page.goto(`/projects/${scoped.project_id}`);
    await expect(
      outsider.page.getByText("对象不存在或当前账号无权访问", { exact: true }),
    ).toBeVisible();
    await expect(
      outsider.page.getByText(scoped.project_name, { exact: true }),
    ).toHaveCount(0);
    expect(
      (
        await outsider.context.request.get(
          `${base}projects/${scoped.project_id}`,
        )
      ).status(),
    ).toBe(403);

    await pmo.page.goto(`/projects/${scoped.project_id}`);
    await pmo.page
      .getByRole("button", { name: "改派 PM", exact: true })
      .click();
    await choose(pmo.page, "新 PM", "合成PM二");
    await pmo.page.getByLabel("改派原因", { exact: true }).fill("合成轮岗验收");
    await pmo.page
      .getByRole("button", { name: "确认改派", exact: true })
      .click();
    await expect(pmo.page.getByLabel("改派原因", { exact: true })).toHaveCount(
      0,
    );
    await expect(
      pmo.page.getByText("合成轮岗验收", { exact: true }).first(),
    ).toBeVisible();
    for (const suffix of ["", "/history", "/trial"]) {
      expect(
        (
          await pm1.context.request.get(
            `${base}projects/${scoped.project_id}${suffix}`,
          )
        ).status(),
      ).toBe(404);
    }
    await pm1.page
      .getByRole("button", { name: "刷新项目", exact: true })
      .click();
    await expect(pm1.page.getByText(/当前无权访问或记录不存在/)).toBeVisible();
    await expect(
      pm1.page.getByText("合成试标准备完成", { exact: true }),
    ).toHaveCount(0);
    await pm2.page.goto(`/projects/${scoped.project_id}`);
    await pm2.page.reload();
    await expect(pm2.page.locator("#page-title")).toContainText(
      scoped.project_name,
    );
    await expect(
      pm2.page.getByText("合成试标准备完成", { exact: true }).first(),
    ).toBeVisible();
    const historyResponse = await pm2.context.request.get(
      `${base}projects/${scoped.project_id}/history`,
    );
    expect(historyResponse.status()).toBe(200);
    const history: Schema["ProjectHistory"] = await historyResponse.json();
    expect(history.operations.map((operation) => operation.action)).toEqual(
      expect.arrayContaining([
        "project.created_from_application",
        "project.updated",
        "project.reassigned",
      ]),
    );
    expect(history.application.snapshot.project_name).toBe(scoped.project_name);
    expect(history.application.snapshot.remarks).not.toBe("PM一浏览器填写备注");
    await pm2.page.screenshot({
      path: info.outputPath("pm-reassigned-project.png"),
      fullPage: true,
    });

    // The compatible child retains its original void/history behavior.
    await pmo.page.goto(`/projects/${childId}`);
    await pmo.page
      .getByRole("button", { name: "作废项目", exact: true })
      .click();
    await pmo.page.getByLabel("作废原因", { exact: true }).fill("合成验收完成");
    await pmo.page
      .getByRole("button", { name: "确认作废", exact: true })
      .click();
    await expect(
      pmo.page.getByText("已作废", { exact: true }).first(),
    ).toBeVisible();
    await expect(
      pmo.page.getByText(child.project_code, { exact: true }).first(),
    ).toBeVisible();
    await expect(
      pmo.page.getByText("创建申请快照", { exact: true }),
    ).toBeVisible();
    await expect(
      pmo.page.getByRole("button", { name: "编辑项目", exact: true }),
    ).toHaveCount(0);
    const childHistoryResponse = await pmo.context.request.get(
      `${base}projects/${childId}/history`,
    );
    expect(childHistoryResponse.status()).toBe(200);
    const childHistory: Schema["ProjectHistory"] =
      await childHistoryResponse.json();
    expect(childHistory.application.snapshot.project_name).toBe("合成子项目");
    expect(childHistory.statuses.map((status) => status.to_status)).toEqual([
      "WAITING_TRIAL",
      "VOIDED",
    ]);
    expect(
      childHistory.operations.map((operation) => operation.action),
    ).toEqual(expect.arrayContaining(["project.created", "project.voided"]));

    // Actual session loss clears a loaded business page on the next 401 response.
    await pm2.context.clearCookies();
    await pm2.page
      .getByRole("button", { name: "刷新项目", exact: true })
      .click();
    await expect(
      pm2.page.getByRole("button", { name: "使用飞书登录", exact: true }),
    ).toBeVisible();
    await expect(
      pm2.page.getByText(scoped.project_name, { exact: true }),
    ).toHaveCount(0);
    await expect(
      pm2.page.getByText("合成试标准备完成", { exact: true }),
    ).toHaveCount(0);
  } finally {
    await Promise.all(
      [admin, pmo, pm1, pm2, outsider].map(({ context }) => context.close()),
    );
  }
});

test("personnel administrator creates a real internal person using the browser form", async ({
  browser,
}, info) => {
  const admin = await asRole(browser, "admin");
  try {
    await admin.page.goto("/people");
    await admin.page
      .getByRole("button", { name: "新建人员", exact: true })
      .click();
    await admin.page.getByLabel("员工编号", { exact: true }).fill("SYNTH-NEW");
    await admin.page.getByLabel("姓名", { exact: true }).fill("合成新增人员");
    await admin.page
      .getByRole("button", { name: "保存人员", exact: true })
      .click();
    await expect(
      admin.page.getByRole("cell", { name: "合成新增人员", exact: true }),
    ).toBeVisible();
    await admin.page.reload();
    await expect(
      admin.page.getByRole("cell", { name: "SYNTH-NEW", exact: true }),
    ).toBeVisible();
    await admin.page.screenshot({
      path: info.outputPath("people-created.png"),
      fullPage: true,
    });
  } finally {
    await admin.context.close();
  }
});
