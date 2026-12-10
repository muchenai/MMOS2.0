import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";

test("position form uses one fixed company with required department and validity", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", (route) => route.fulfill({ json: {
    permissions_mode: "GRANULAR", operations: {
      "organization.view_departments": true, "organization.view_positions": true,
      "organization.create_position": true,
    }, manage_organization: false,
  } }));
  await page.route("**/api/v1/organization/departments", (route) => route.fulfill({ json: [{
    organization_id: 2, organization_code: "D2", organization_name: "研发部", organization_type: "DEPARTMENT",
    company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", parent_id: 1, version: 0, status: "ACTIVE",
  }] }));
  await page.route("**/api/v1/organization/department-options", (route) => route.fulfill({ json: [
    { id: 1, name: "重庆沐晨人工智能科技有限公司", company_id: 1, kind: "COMPANY", version: 0 },
    { id: 2, name: "研发部", company_id: 1, kind: "DEPARTMENT", version: 0 },
  ] }));
  await page.route("**/api/v1/organization/structure/position-configuration-options**", (route) =>
    route.fulfill({ json: { key_position_type: [], bonus_level: [] } }),
  );
  await page.route("**/api/v1/organization/structure/manager-options**", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/v1/organization/positions", (route) => route.fulfill({ json: [] }));
  let submitted: unknown;
  await page.route("**/api/v1/organization/structure/positions", (route) => {
    if (route.request().method() === "POST") {
      submitted = route.request().postDataJSON();
      return route.fulfill({ json: { position_id: 3, company_id: 1, department_id: 2, position_name: "工程师", validity_mode: "ALWAYS_ENABLED", version: 0, status: "ACTIVE" } });
    }
    return route.fallback();
  });
  await page.goto("/organization");
  await expect(page.getByRole("tree")).toContainText("研发部");
  await page.getByRole("tab", { name: "职位" }).click();
  await page.getByRole("button", { name: "新建职位" }).click();
  const dialog = page.getByRole("dialog", { name: "新建职位" });
  await expect(dialog.getByText("重庆沐晨人工智能科技有限公司")).toBeVisible();
  await dialog.getByRole("combobox", { name: "所属部门" }).click();
  await page.locator(".ant-select-item-option-content").getByText("研发部", { exact: true }).click();
  await dialog.getByRole("combobox", { name: "有效性模式" }).click();
  await page.locator(".ant-select-item-option-content").getByText("永久启用", { exact: true }).click();
  await dialog.getByLabel("职位名称").fill("工程师");
  await dialog.getByRole("button", { name: /^保\s*存$/ }).click();
  await expect.poll(() => submitted).toEqual({
    name: "工程师", company_id: 1, department_id: 2, default_manager_id: null,
    key_position_type: "", bonus_level: "", validity_mode: "ALWAYS_ENABLED",
    valid_from: null, valid_until: null, status: "ACTIVE",
    expected_version: null, idempotency_key: expect.any(String),
  });
  await expect(dialog).toHaveCount(0);
});

async function authorizeHr(page: Page) {
  await page.route("**/api/v1/annotation-projects/notifications/unread-count", (route) =>
    route.fulfill({ json: { count: 0 } }),
  );
  await page.route("**/api/v1/approvals/todos/count", (route) =>
    route.fulfill({ json: { count: 0 } }),
  );
  await page.route("**/api/v1/iam/session", (route) =>
    route.fulfill({
      json: {
        authenticated: true,
        configured: true,
        sso_enabled: true,
        user: {
          id: 1,
          display_name: "人事管理员",
          employee_no: "HR001",
          permissions: [],
        },
      },
    }),
  );
  await page.route("**/api/v1/annotation-projects/capabilities", (route) =>
    route.fulfill({
      json: {
        permissions_mode: "LEGACY", operations: {},
        can_view_projects: false,
        can_edit_projects: false,
        manage_all_projects: false,
        manage_customers: false,
        manage_people: true,
        manage_person_links: false,
        manage_assignments: true,
        manage_organization: true,
        manage_directory_sync: true,
        person_id: null,
      },
    }),
  );
}

test("scoped department creation uses action options without disclosing the company root", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", (route) => route.fulfill({ json: {
    permissions_mode: "GRANULAR", operations: {
      "organization.view_departments": true, "organization.create_department": true,
    },
  } }));
  await page.route("**/api/v1/organization/departments", (route) =>
    route.fulfill({ json: [{ organization_id: 9, organization_code: "D9", organization_name: "授权部门",
      parent_id: 2, company_id: 1, status: "ACTIVE", version: 0 }] }),
  );
  await page.route("**/api/v1/organization/structure/departments", (route) => {
    if (route.request().method() === "POST") return route.fulfill({ json: { organization_id: 12 } });
    return route.fallback();
  });
  let operation: string | null = null;
  await page.route((url) => url.pathname === "/api/v1/organization/department-options", (route) => {
    operation = new URL(route.request().url()).searchParams.get("operation");
    return route.fulfill({ json: [{ id: 9, name: "授权部门", company_id: 1, kind: "DEPARTMENT", version: 0 }] });
  });
  await page.goto("/organization");
  await expect(page.getByRole("tree")).toContainText("授权部门");
  await page.getByRole("button", { name: "新建部门" }).click();
  const dialog = page.getByRole("dialog", { name: "新建部门" });
  await dialog.getByLabel("部门名称").fill("下级小组");
  await expect(dialog.getByLabel("上级部门").locator("..", { has: page.locator("input") })).toBeVisible();
  expect(operation).toBe("create_department");
  const submitted = page.waitForRequest((req) => req.method() === "POST" && new URL(req.url()).pathname === "/api/v1/organization/structure/departments");
  await dialog.getByRole("button", { name: /^保\s*存$/ }).click();
  expect((await submitted).postDataJSON()).toEqual({
    name: "下级小组", company_id: 1, parent_id: 9, status: "ACTIVE",
    expected_version: null, idempotency_key: expect.any(String),
    sort_order: 0, remarks: "", manager_user_id: null,
  });
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "职位" })).toHaveCount(0);
});

test("HR administrator can adjust an assignment in the personnel dialog", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/hr/people?**", (route) =>
    route.fulfill({ json: { count: 1, items: [{ person_id: 10, employee_no: "E010", name: "张三", status: "ACTIVE", person_type: "EMPLOYEE", organization_id: null, position_id: null, manager_id: null }] } }),
  );
  await page.route("**/api/v1/organization/departments", (route) =>
    route.fulfill({ json: [{ organization_id: 2, organization_code: "D00002", organization_name: "研发部", parent_id: null, status: "ACTIVE" }] }),
  );
  await page.route("**/api/v1/organization/positions", (route) =>
    route.fulfill({ json: [{ position_id: 3, position_code: "P00003", position_name: "工程师", organization_id: 2, status: "ACTIVE" }] }),
  );
  await page.route((url) => url.pathname === "/api/v1/hr/assignment-options", (route) =>
    route.fulfill({ json: { company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", assignment_version: 0,
      departments: [{ id: 2, name: "研发部", code: "D2", version: 1 }], positions: [{ id: 3, name: "工程师", code: "P3", version: 1 }], managers: [] } }),
  );
  let previewCommand: unknown;
  await page.route("**/api/v1/hr/people/10/assignments/preview", (route) => {
    previewCommand = route.request().postDataJSON();
    return route.fulfill({ json: { person_id: 10, assignment_version: 0, authorization_revision: 1, preview_token: "signed-preview",
      before: { company_id: null, department_id: null, position_id: null, manager_id: null },
      after: { company_id: 1, department_id: 2, position_id: null, manager_id: null },
      operations_before: [], operations_after: [], potential_permissions: [], login_ready: false,
    } });
  });
  let savedAssignment: unknown;
  await page.route("**/api/v1/hr/people/10/assignments", async (route) => {
    if (route.request().method() === "POST") {
      savedAssignment = route.request().postDataJSON();
      await route.fulfill({ json: { assignment_id: 15, company_id: 1, department_id: 2, position_id: null, manager_id: null,
        effective_from: "2026-10-10", effective_to: null, status: "ACTIVE", changed_by_id: 1, change_reason: "组织调整", result_version: 1 } });
    } else {
      await route.fulfill({ json: { items: [] } });
    }
  });

  await page.goto("/people");
  await page.getByRole("button", { name: "任职管理" }).click();
  const dialog = page.getByRole("dialog", { name: "张三 · 任职管理" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("combobox", { name: "部门" }).click();
  await page.getByTitle("研发部").click();
  await dialog.getByRole("textbox", { name: "变更原因" }).fill("组织调整");
  await dialog.getByRole("button", { name: "预览变更影响" }).click();
  await expect(dialog.getByText("确认任职变更影响")).toBeVisible();
  expect(savedAssignment).toBeUndefined();
  await dialog.getByRole("button", { name: "确认变更" }).click();
  const command = { company_id: 1, department_id: 2, position_id: null, manager_id: null, expected_version: 0, idempotency_key: expect.any(String), reason: "组织调整" };
  expect(previewCommand).toEqual(command);
  await expect.poll(() => savedAssignment).toEqual({ ...command, preview_token: "signed-preview" });
});

test("old Feishu preview confirmation fails closed during the upgrade", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", route => route.fulfill({ json: {
    permissions_mode: "GRANULAR", operations: { "integration.view_sync": true, "integration.confirm_import": true },
  } }));
  await page.route("**/api/v1/integrations/feishu/configs", route => route.fulfill({ json: [{
    id: 1, version: 1, company_name: "合成公司", tenant_key: "tenant-1", read_enabled: true,
    authority_mode: "INITIALIZING", can_confirm_import: true, can_manage_mapping: false,
  }] }));
  const batch = {
    id: 5,
    created_at: "2026-09-28T10:00:00Z",
    status: "PREVIEW",
    mode: "INITIAL",
    schema_version: 1,
    version: 1,
    read_only: true,
    scope: { department_ids: ["dep-1"], visible_users: 1 },
    summary: { departments: 1, people: 1 },
    error_code: "",
    tenant_key: "tenant-1",
    requested_by_id: 1,
    confirmed_by_id: null,
    confirmed_at: null,
    departments: [{ external_id: "dep-1", parent_external_id: "0", name: "研发部", classification: "NEW", decision: "CREATE", organization_id: null }],
    items: [{ open_id: "ou-1", employee_no: "E010", name: "张三", status: "ACTIVE", job_title: "工程师", department_ids: ["dep-1"], classification: "NEW", decision: "IMPORT", chosen_department_id: "dep-1", chosen_position_id: null, chosen_position_name: "工程师", person_id: null }],
  };
  await page.route(/\/api\/v1\/integrations\/feishu\/directory\/batches(?:\?.*)?$/, (route) =>
    route.fulfill({ json: [batch] }),
  );
  await page.route("**/api/v1/integrations/feishu/directory/batches/5", (route) =>
    route.fulfill({ json: batch }),
  );
  await page.route(/\/api\/v1\/integrations\/feishu\/directory\/batches\/5\/items(?:\?.*)?$/, route => route.fulfill({ json: { items: [], total: 0 } }));
  await page.route("**/api/v1/organization/departments", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/v1/organization/positions", (route) =>
    route.fulfill({ json: [] }),
  );
  let confirmations = 0;
  await page.route("**/api/v1/integrations/feishu/directory/batches/5/confirm", async (route) => {
    confirmations += 1;
    await route.fulfill({ status: 503, json: { detail: "通讯录导入确认升级中，请勿使用旧批次写入人员或任职" } });
  });

  await page.goto("/directory-sync");
  await page.getByRole("button", { name: "同步记录" }).click();
  await page.getByRole("button", { name: "查看结果" }).click();
  const dialog = page.getByRole("region", { name: "同步流程" });
  await expect(dialog.getByText("历史批次仅可查看")).toBeVisible();
  await expect(dialog.getByText("张三", { exact: true })).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: "导入检查" })).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: /确认.*导入/ })).toHaveCount(0);
  expect(confirmations).toBe(0);
  await expect(dialog).toBeVisible();
});

test("historical contract preview hides downloads for a viewer", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", route => route.fulfill({ json: {
    permissions_mode: "GRANULAR",
    operations: { "hr.view_people": true, "hr.view_employmentcontract": true },
  } }));
  await page.route(url => url.pathname === "/api/v1/hr/historical-contracts", route => route.fulfill({ json: {
    count: 1, can_add: false,
    items: [{
      id: 15, person_name: "历史员工", execution: { state: "expired" },
      has_original: true, can_view_original: true, can_download_original: false,
    }],
  } }));

  await page.goto("/hr/contracts");
  const drawer = page.getByRole("dialog", { name: "历史合同" });
  await expect(drawer.getByText("历史员工")).toBeVisible();
  await expect(drawer.getByRole("link", { name: "查看原件" }))
    .toHaveAttribute("href", "/api/v1/hr/historical-contracts/15/pdf?download=false");
  await expect(drawer.getByRole("link", { name: "下载原件" })).toHaveCount(0);
  await expect(drawer.getByRole("button", { name: "补录合同" })).toHaveCount(0);
});

test("recruiting staff can issue a direct onboarding material link without a candidate", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", route => route.fulfill({ json: {
    permissions_mode: "GRANULAR", operations: { "hr.issue_onboarding_material_links": true },
  } }));
  let issued = 0;
  await page.route("**/api/v1/hr/onboarding-materials/manual-link", route => {
    ++issued;
    return route.fulfill({ json: {
      path: `/api/v1/public/onboarding-materials/#synthetic-token-${issued}`, expires_at: "2026-11-23T09:00:00Z",
    } });
  });

  await page.goto("/hr/onboarding-materials");
  await expect(page.getByRole("tab", { name: "已提交资料" })).toHaveCount(0);
  await expect(page.getByText("填写链接已生成")).toBeVisible();
  await expect(page.getByRole("link", { name: "打开资料填写页" }))
    .toHaveAttribute("href", /\/api\/v1\/public\/onboarding-materials\/\?return_to=.*#synthetic-token-1$/);
  await expect(page.getByRole("button", { name: /复制填写链接/ })).toBeVisible();
  await page.getByRole("button", { name: "生成填写链接" }).click();
  await expect(page.getByRole("link", { name: "打开资料填写页" }))
    .toHaveAttribute("href", /\/api\/v1\/public\/onboarding-materials\/\?return_to=.*#synthetic-token-2$/);
  expect(issued).toBe(2);
});

test("HR reviews an unmatched Offer submission without opening the candidate list", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", route => route.fulfill({ json: {
    permissions_mode: "GRANULAR", operations: { "hr.review_onboarding_materials": true },
  } }));
  await page.route(url => url.pathname === "/api/v1/hr/onboarding-materials/submissions", route => route.fulfill({ json: {
    count: 1, items: [{
      id: 15, source_key: "offer:before-candidate", recruitment_number: "",
      match_status: "REVIEW", match_issue: "missing_number", submitted_at: "2026-11-16T09:00:00Z",
    }],
  } }));
  await page.route("**/api/v1/hr/onboarding-materials/15/", route => route.fulfill({ json: {
    recruitment_number: "", match_status: "待核对", match_issue: "missing_number",
    submitted_at: "2026-11-16T09:00:00Z", fields: [{ label: "姓名", value: "未入库应聘者" }], attachments: [],
  } }));
  let retries = 0;
  await page.route("**/api/v1/hr/onboarding-materials/15/retry-match-result", route => {
    ++retries;
    return route.fulfill({ json: {
      intake_id: 15, reason: "missing_number", changed: false,
      match_status: "REVIEW", match_issue: "missing_number",
    } });
  });

  await page.goto("/hr/onboarding-materials");
  await expect(page.getByText("招聘来源暂未提供编号")).toBeVisible();
  await expect(page.getByRole("tab", { name: "打开入职资料填写页" })).toHaveCount(0);
  await page.getByRole("button", { name: "查看资料" }).click();
  const dialog = page.getByRole("dialog", { name: "入职资料" });
  await expect(dialog.getByText("未入库应聘者")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "重新核对关联" }).click();
  await expect(page.getByRole("status")).toContainText("资料 #15 · 关联结果无变化。Offer 来源缺少招聘编号。");
  expect(retries).toBe(1);
});

test("onboarding applicant can replace one invalid attachment without reselecting other files", async ({ page }) => {
  const scriptPath = new URL("../../../apps/erp-server/src/modules/hr/static/hr/material_intake.js", import.meta.url);
  const script = await readFile(scriptPath, "utf8");
  const posted: Buffer[] = [];
  await page.route("**/material-upload-script.js", route =>
    route.fulfill({ contentType: "application/javascript", body: script }));
  await page.route("**/onboarding-materials/", async route => {
    if (route.request().method() === "POST") {
      posted.push(route.request().postDataBuffer() ?? Buffer.alloc(0));
      const result = posted.length === 1
        ? { submitted: false, error: "", fields: { bank_file: [{ message: "请上传有效 PDF。" }] } }
        : { submitted: true, error: "", fields: {} };
      await route.fulfill({ status: posted.length === 1 ? 422 : 200, json: result });
      return;
    }
    const body = posted.length === 2 ? '<p role="status">你的入职资料已提交。</p>' : `
      <script defer src="/material-upload-script.js"></script>
      <form id="materials" method="post" enctype="multipart/form-data">
        <select name="identity_type"><option>中国大陆居民</option></select>
        <select name="has_previous_name"><option value="0">没有</option></select>
        <p class="field"><input name="entered_on"></p><p class="field"><input name="leaves_on"></p><p class="field"><input name="previous_name"></p>
        <label>证件附件<input type="file" required name="identity_file"></label>
        <label>学历证明附件<input type="file" required name="education_file"></label>
        <label>银行卡附件<input type="file" required name="bank_file"></label>
        <div id="material-feedback" role="alert" tabindex="-1" hidden></div>
        <button type="submit">提交资料</button>
      </form>`;
    await route.fulfill({
      contentType: "text/html; charset=utf-8", body, headers: {
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src 'self'; form-action 'self'",
      },
    });
  });
  await page.goto("/onboarding-materials/");
  const file = (name: string) => ({ name, mimeType: "application/pdf", buffer: Buffer.from("synthetic") });
  await page.getByLabel("证件附件").setInputFiles(file("identity.pdf"));
  await page.getByLabel("学历证明附件").setInputFiles(file("degree.pdf"));
  await page.getByLabel("银行卡附件").setInputFiles(file("invalid.pdf"));
  await page.getByRole("button", { name: "提交资料" }).click();
  await expect(page.getByRole("alert")).toContainText("请上传有效 PDF。");
  await expect(page.getByLabel("证件附件")).toHaveValue(/identity.pdf$/);
  await expect(page.getByLabel("学历证明附件")).toHaveValue(/degree.pdf$/);
  await page.getByLabel("银行卡附件").setInputFiles(file("bank.pdf"));
  await page.getByRole("button", { name: "提交资料" }).click();
  await expect(page.getByRole("status")).toHaveText("你的入职资料已提交。");
  for (const name of ["identity.pdf", "degree.pdf", "bank.pdf"]) {
    expect(posted[1].toString()).toContain(`filename="${name}"`);
  }
});

test("onboarding applicant can paste PNG/JPG screenshots into identity and education fields", async ({ page }) => {
  const scriptPath = new URL("../../../apps/erp-server/src/modules/hr/static/hr/material_intake.js", import.meta.url);
  const script = await readFile(scriptPath, "utf8");
  const posted: Buffer[] = [];
  await page.route("**/material-upload-script.js", route =>
    route.fulfill({ contentType: "application/javascript", body: script }));
  await page.route("**/onboarding-materials/", async route => {
    if (route.request().method() === "POST") {
      posted.push(route.request().postDataBuffer() ?? Buffer.alloc(0));
      await route.fulfill({ status: 200, json: { submitted: true, error: "", fields: {} } });
      return;
    }
    const body = posted.length === 1 ? '<p role="status">你的入职资料已提交。</p>' : `
      <script defer src="/material-upload-script.js"></script>
      <form id="materials" method="post" enctype="multipart/form-data">
        <select name="identity_type"><option>中国大陆居民</option></select>
        <select name="has_previous_name"><option value="0">没有</option></select>
        <p class="field"><input name="entered_on"></p><p class="field"><input name="leaves_on"></p><p class="field"><input name="previous_name"></p>
        <label>证件附件<input type="file" required name="identity_file"></label>
        <label>学历证明附件<input type="file" required name="education_file"></label>
        <label>银行卡附件<input type="file" required name="bank_file"></label>
        <div id="material-feedback" role="alert" tabindex="-1" hidden></div>
        <button type="submit">提交资料</button>
      </form>`;
    await route.fulfill({
      contentType: "text/html; charset=utf-8", body, headers: {
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src 'self'; form-action 'self'",
      },
    });
  });
  await page.goto("/onboarding-materials/");
  const identityZone = page.getByLabel("证件粘贴上传区");
  const educationZone = page.getByLabel("学历证明粘贴上传区");
  await expect(identityZone).toBeVisible();
  await expect(educationZone).toBeVisible();
  await expect(page.getByLabel(/银行卡.*粘贴/)).toHaveCount(0);

  await identityZone.evaluate((node) => {
    const dt = new DataTransfer();
    dt.items.add(new File(["png-data"], "image.png", { type: "image/png" }));
    node.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
  });
  await expect(page.getByText(/已粘贴：粘贴截图-\d{8}-\d{6}\.png/)).toBeVisible();

  await educationZone.evaluate((node) => {
    const dt = new DataTransfer();
    dt.items.add(new File(["jpg-data"], "degree.jpeg", { type: "image/jpeg" }));
    node.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
  });
  await expect(page.getByText(/已粘贴：degree\.jpg/)).toBeVisible();

  await page.getByLabel("银行卡附件").setInputFiles({ name: "bank.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4") });
  await page.getByRole("button", { name: "提交资料" }).click();
  await expect(page.getByRole("status")).toHaveText("你的入职资料已提交。");
  const bodyText = posted[0].toString("utf8");
  expect(bodyText).toMatch(/filename="(?:粘贴截图|[^"]+)\.png"/);
  expect(bodyText).toContain('filename="degree.jpg"');
  expect(bodyText).toContain('filename="bank.pdf"');
});

test("historical contract change history shows old and new field values", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", route => route.fulfill({ json: {
    permissions_mode: "GRANULAR",
    operations: { "hr.view_people": true, "hr.view_employmentcontract": true },
  } }));
  await page.route(url => url.pathname === "/api/v1/hr/historical-contracts", route => route.fulfill({ json: {
    count: 1, can_add: false, items: [{
      id: 15, person_name: "历史员工", execution: { state: "expired" }, has_original: false,
      can_edit: true, revision: 1,
    }],
  } }));
  await page.route(url => url.pathname === "/api/v1/hr/historical-contracts/15/changes", route => route.fulfill({ json: {
    count: 1, items: [{
      id: 1, actor_id: 7, revision: 1, reason: "核对原件", created_at: "2026-11-16T09:00:00Z",
      changes: [{ field: "contract_number", before: "H-OLD", after: "H-NEW" }],
    }],
  } }));

  await page.goto("/hr/contracts");
  await page.getByRole("button", { name: "更正记录" }).click();
  const history = page.getByRole("dialog", { name: "历史合同更正记录" });
  await expect(history.getByText(/H-OLD.*H-NEW/)).toBeVisible();
  await expect(history.getByText("核对原件")).toBeVisible();
});

test("operator can request verification of non-creation without entering a task ID", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", route => route.fulfill({ json: {
    permissions_mode: "GRANULAR", operations: { "hr.view_onboarding_cases": true },
  } }));
  let queued = false;
  await page.route(url => url.pathname === "/api/v1/hr/onboarding-contract-samples/page", route => route.fulfill({ json: {
    total: 1,
    page: 1,
    page_size: 20,
    filter_options: { contract_types: [] },
    items: [{
      id: 9, onboarding_id: 3, person_name: "待核对员工", contract_status: "unknown",
      launch_status: queued ? "retry_ready" : "needs_review",
      recovery_reference: queued ? null : "request-original",
      can_verify_retry: !queued,
    }],
  } }));
  await page.route("**/api/v1/hr/onboarding-contract-samples/3/verify-retry", route => {
    expect(route.request().postDataJSON()).toEqual({
      reference: "request-original", reason: "按供应方反馈核对",
    });
    queued = true;
    return route.fulfill({ json: true });
  });
  await page.goto("/hr/contracts");
  await page.getByRole("button", { name: "查看详情" }).click();
  await page.getByRole("button", { name: "核验未创建并续办" }).click();
  const confirmation = page.getByRole("dialog", { name: "核验未创建并续办" });
  await expect(confirmation.getByText("request-original")).toBeVisible();
  await expect(confirmation.getByLabel("法大大任务编号")).toHaveCount(0);
  await confirmation.getByLabel("核对依据").fill("按供应方反馈核对");
  await confirmation.getByRole("button", { name: "核验并安排续办" }).click();
  await expect(page.getByRole("cell", { name: "待重新发起", exact: true })).toBeVisible();
});
