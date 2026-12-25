import { legacyCapabilities } from "../test/fixtures";
import { fullFinanceAccess, withFinanceFields } from "../test/financeFixtures";
import { invoiceWorkFixture } from "../test/invoiceWorkFixture";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { PERMISSIONS_CHANGED_EVENT } from "../features/projects/permissions";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { AppProviders } from "./AppProviders";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../shared/api/client", () => ({
  erpApi: { GET: get, POST: post },
  AUTH_EXPIRED_EVENT: "erp:auth-expired",
}));
const authorized = {
  authenticated: true,
  configured: true,
  sso_enabled: true,
  user: {
    id: 1,
    display_name: "测试员工",
    employee_no: "E001",
    permissions: [],
  },
};
const pmCapabilities = {
  ...legacyCapabilities,
  can_view_projects: true,
  can_edit_projects: true,
  manage_all_projects: false,
  manage_customers: false,
  manage_people: false,
  manage_person_links: false,
  person_id: 7,
};

it.each([true, false])("requires the explicit PMO billing operation for application routes (%s)", async allowed => {
  // This verifies route authorization, not cold Vite chunk transformation time.
  await Promise.all([import("../features/projects/BusinessPages"), import("../features/settlement/BillingApplications")]);
  window.history.replaceState(null, "", "/billing-applications/9");
  get.mockImplementation((path: string) => Promise.resolve({
    data: path === "/api/v1/iam/session" ? authorized
      : path.endsWith("/capabilities") ? { ...pmCapabilities, permissions_mode: "GRANULAR", operations: { "annotation.approve_acceptance": true, "annotation.manage_billing_applications": allowed } }
      : path.endsWith("/billing-applications/{application_id}") ? { id: 9, version: 1, status: "SUBMITTED", total_amount: "10.00", customer_name: "客户", members: [], application_history: [] }
      : { count: 0, items: [] },
    response: new Response(),
  }));
  renderApp();
  if (allowed) expect(await screen.findByRole("heading", { name: "开票申请 #9" }, { timeout: 10000 })).toBeInTheDocument();
  else {
    await screen.findByText("对象不存在或当前账号无权访问");
    expect(screen.queryByRole("heading", { name: "开票申请 #9" })).not.toBeInTheDocument();
    expect(get.mock.calls.some(([path]) => path.includes("/billing-applications/"))).toBe(false);
  }
});

it("opens personnel change pages from the group and switches the renewal tabs", async () => {
  await Promise.all([
    import("../features/projects/BusinessPages"),
    import("../features/hr/LocalOnboardingPage"),
    import("../features/hr/OfferMaterialsPage"),
    import("../features/hr/ContractRenewalsPage"),
  ]);
  window.history.replaceState(null, "", "/hr/onboarding");
  get.mockImplementation((endpoint: string) => Promise.resolve({
    data: endpoint === "/api/v1/iam/session" ? authorized
      : endpoint.endsWith("/capabilities") ? { ...pmCapabilities, permissions_mode: "GRANULAR", operations: {
        "hr.view_onboarding_cases": true, "hr.review_onboarding_materials": true,
        "hr.view_employmentcontract": true, "hr.change_employmentcontract": true,
      } }
      : endpoint.endsWith("/onboarding-materials/submissions") ? { count: 0, items: [] }
        : endpoint.endsWith("/contract-renewals") ? { count: 0, items: [], source_state: "NO_RECORDS" } : [],
    response: new Response(),
  }));
  renderApp();
  expect(await screen.findByLabelText("入职清单", {}, { timeout: 5000 })).toBeInTheDocument();
  const sidebar = within(screen.getByRole("navigation", { name: "主要导航" }));
  expect(sidebar.getByText("人事变动").closest("li")).toHaveClass("ant-menu-submenu-open");

  fireEvent.click(sidebar.getByRole("menuitem", { name: "入职资料表" }));
  expect(await screen.findByLabelText("入职资料表")).toBeInTheDocument();
  expect(window.location.pathname).toBe("/hr/onboarding-materials");

  fireEvent.click(sidebar.getByRole("menuitem", { name: "续签管理" }));
  expect(await screen.findByLabelText("续签管理")).toBeInTheDocument();
  expect(window.location.pathname).toBe("/hr/renewals");
  expect(screen.getByRole("tab", { name: "实习生续签" })).toHaveAttribute("aria-selected", "true");
  const headers = await screen.findAllByRole("columnheader");
  expect(headers.map(header => header.textContent)).toEqual([
    "人员", "原合同到期", "续签期限", "当前进度", "待处理人", "操作",
  ]);
  fireEvent.click(screen.getByRole("tab", { name: "全职员工续签" }));
  expect(screen.getByRole("tab", { name: "全职员工续签" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByText("暂无续签记录")).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "姓名或员工编号" })).not.toBeDisabled();
});

it("denies direct access to renewal management for a contract viewer", async () => {
  window.history.replaceState(null, "", "/hr/renewals");
  get.mockImplementation((endpoint: string) => Promise.resolve({
    data: endpoint === "/api/v1/iam/session" ? authorized
      : endpoint.endsWith("/capabilities") ? { ...pmCapabilities, permissions_mode: "GRANULAR", operations: {
        "hr.view_employmentcontract": true, "hr.change_employmentcontract": false,
      } } : [],
    response: new Response(),
  }));
  renderApp();
  expect(await screen.findByText("对象不存在或当前账号无权访问")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "续签管理" })).not.toBeInTheDocument();
  expect(screen.queryByText("人事变动")).not.toBeInTheDocument();
});

it.each([true, false])("loads the approval directory through the authenticated shell only with both grants (%s)", async allowed => {
  const route = "/hr-approvals/types/OUTING_REQUEST";
  const directoryEndpoint = "/api/v1/integrations/feishu/hr-approval-definitions";
  window.history.replaceState(null, "", route);
  get.mockImplementation((path: string) => Promise.resolve({
    data: path === "/api/v1/iam/session" ? authorized
      : path.endsWith("/capabilities") ? { ...pmCapabilities, permissions_mode: "GRANULAR", operations: {
        "hr.view_people": true, "integration.view_approval_events": allowed,
      } }
      : path === directoryEndpoint ? { items: [{
        category: "OUTING_REQUEST", name: "外出申请", route,
        definition_status: "VERIFIED", records_status: "PENDING", records_query_type: null,
        can_read_records: false, can_create: false, can_handle: false,
        reason_code: "records_not_connected", reason_text: "飞书表单定义及字段已核实。", verified_at: "2026-11-18T03:45:51Z",
      }] } : { count: 0, items: [], feishu_configured: false, feishu_readiness: "PROFILE_NOT_HR",
        official_submission_enabled: false, observation_enabled: false, feishu_pending_reads: false, local_status: "DISABLED" },
    response: new Response(),
  }));

  renderApp();
  if (allowed) {
    expect(await screen.findByLabelText("外出申请", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(await screen.findByText("飞书外出审批读取未配置")).toBeInTheDocument();
    const navigation = within(screen.getByRole("navigation", { name: "主要导航" }));
    expect(navigation.getByRole("menuitem", { name: "外出申请" })).toHaveClass("ant-menu-item-selected");
  } else {
    await screen.findByText("对象不存在或当前账号无权访问");
  }
  expect(get.mock.calls.filter(([path]) => path === directoryEndpoint)).toHaveLength(allowed ? 1 : 0);
  expect(get.mock.calls.some(([path]) => /\/feishu\/approvals(?:\/|$)/.test(path))).toBe(false);
});

function renderApp() {
  return render(
    <AppProviders>
      <App />
    </AppProviders>,
  );
}
beforeEach(() => {
  window.history.replaceState(null, "", "/");
  sessionStorage.clear();
  get.mockReset();
  post.mockReset();
  get.mockResolvedValue({
    data: authorized,
    response: new Response(null, { status: 200 }),
  });
});

describe("App", () => {
  it("shows the work avatar only in the top bar and falls back on image failure", async () => {
    const src = "/api/v1/iam/avatar/" + "a".repeat(64);
    get.mockResolvedValue({ data: { ...authorized, user: { ...authorized.user, avatar_url: src } }, response: new Response() });
    window.history.replaceState(null, "", "/account");
    renderApp();
    const button = await screen.findByRole("button", { name: "测试员工的个人菜单" });
    await screen.findByRole("heading", { name: "我的账号" });
    const image = button.querySelector("img");
    expect(image).toHaveAttribute("src", src);
    expect(document.querySelectorAll(".erp-person-avatar")).toHaveLength(1);
    expect(within(screen.getByRole("main")).getByText("测试员工")).toBeVisible();
    fireEvent.error(image!);
    expect(within(button).getByText("测")).toBeVisible();
  });

  it("shows the MMOS brand on the configured login page", async () => {
    get.mockResolvedValue({
      data: {
        authenticated: false,
        sso_enabled: true,
        configured: true,
        user: null,
      },
      response: new Response(null, { status: 200 }),
    });
    renderApp();

    expect(await screen.findByRole("heading", { name: "MMOS" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "MMOS 标志" })).toHaveAttribute(
      "src",
      "/brand/mmos-2.0-icon.svg",
    );
    expect(
      screen.queryByRole("button", { name: /重新检查登录状态/ }),
    ).not.toBeInTheDocument();
  });

  it("shows the MMOS brand in the authenticated shell", async () => {
    renderApp();

    await screen.findByRole("button", { name: "测试员工的个人菜单" });
    const brand = document.querySelector(".erp-brand")!;
    expect(brand.querySelector("img")).toHaveAttribute("src", "/brand/mmos-2.0-logo.svg");
    expect(brand.querySelector("img")).toHaveAttribute("alt", "MMOS");
    expect(brand.textContent).toBe("");
  });

  it.each(["hover", "click"])("opens the personal menu with %s and navigates to both pages", async (trigger) => {
    renderApp();
    const button = await screen.findByRole("button", { name: "测试员工的个人菜单" });
    if (trigger === "hover") fireEvent.mouseEnter(button);
    else fireEvent.click(button);
    fireEvent.click(await screen.findByRole("menuitem", { name: "个人中心" }));
    expect(await screen.findByRole("heading", { name: "我的账号" })).toBeInTheDocument();
    expect(screen.getByText("E001")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/account");
    await waitFor(() => expect(button).toHaveAttribute("aria-expanded", "false"));

    fireEvent.click(button);
    fireEvent.click(await screen.findByRole("menuitem", { name: "我的设置" }));
    expect(await screen.findByRole("heading", { name: "我的设置" })).toBeInTheDocument();
    expect(screen.getByText("暂无可配置的个人设置")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/settings");
  });

  it("opens the personal menu using the keyboard", async () => {
    renderApp();
    const button = await screen.findByRole("button", { name: "测试员工的个人菜单" });
    button.focus();
    fireEvent.keyDown(button, { key: "ArrowDown" });
    expect(await screen.findByRole("menuitem", { name: "个人中心" })).toBeInTheDocument();
    expect(button).toHaveAttribute("aria-expanded", "true");
  });

  it("keeps the signed-in shell on refresh while session revalidates", () => {
    sessionStorage.setItem("erp.session", JSON.stringify(authorized));
    get.mockReturnValue(new Promise(() => {}));
    renderApp();
    expect(screen.getByText("测试员工")).toBeInTheDocument();
    expect(screen.queryByText("正在检查登录状态")).not.toBeInTheDocument();
  });

  it("omits engineering documentation from business navigation", async () => {
    renderApp();
    await screen.findByText("测试员工");
    expect(screen.queryByText("系统说明")).not.toBeInTheDocument();
  });

  it("renders grouped project navigation from backend capabilities", async () => {
    get.mockImplementation((path: string) =>
      Promise.resolve({
        data:
          path === "/api/v1/iam/session" ? authorized : pmCapabilities,
        response: new Response(null, { status: 200 }),
      }),
    );
    renderApp();

    fireEvent.click(await screen.findByText("项目中心", undefined, { timeout: 10_000 }));
    expect(await screen.findByText("项目主库")).toBeInTheDocument();
    expect(screen.getByText("需求列表")).toBeInTheDocument();
    expect(screen.queryByText("可承接需求")).not.toBeInTheDocument();
  });

  it("routes an eligible PM to the requirement list", async () => {
    window.history.replaceState(null, "", "/requirements");
    get.mockImplementation((path: string) => {
      const data =
        path === "/api/v1/iam/session"
          ? authorized
          : path === "/api/v1/annotation-projects/capabilities"
            ? pmCapabilities
            : { count: 0, items: [] };
      return Promise.resolve({
        data,
        response: new Response(null, { status: 200 }),
      });
    });
    renderApp();

    expect(await screen.findByText("暂无需求", {}, { timeout: 10_000 })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "需求列表" })).toBeVisible();
  });

  it.each([
    ["/acceptances", "验收管理", "/api/v1/annotation-projects/acceptances"],
    ["/invoices", "开票", "/api/v1/annotation-projects/finance/invoice-matters"],
    ["/receipts", "回款", "/api/v1/annotation-projects/settlement/receipts"],
  ])("loads a real paginated ledger at %s", async (path, title, endpoint) => {
    window.history.replaceState(null, "", path);
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized
        : requestPath.endsWith("/capabilities") ? { ...pmCapabilities, can_view_settlement: true, finance_fields: { invoice: fullFinanceAccess("invoice") } }
          : { count: 0, items: [] },
      response: new Response(null, { status: 200 }),
    }));
    renderApp();
    expect(await screen.findByRole("region", { name: title }, { timeout: 5_000 })).toBeInTheDocument();
    await waitFor(() => expect(get).toHaveBeenCalledWith(endpoint,
      expect.objectContaining({ params: { query: expect.objectContaining({ offset: 0, limit: 20 }) } })));
    expect(within(screen.getByRole("main")).getAllByRole("table").length).toBeGreaterThan(0);
    expect(screen.queryByText("登记发票")).not.toBeInTheDocument();
    expect(screen.queryByText("登记收款")).not.toBeInTheDocument();
    if (path === "/invoices") {
      fireEvent.click(screen.getByRole("tab", { name: "发票" }));
      await waitFor(() => expect(get).toHaveBeenCalledWith(
        "/api/v1/annotation-projects/settlement/invoices",
        expect.objectContaining({ params: { query: expect.objectContaining({ offset: 0, limit: 20 }) } }),
      ));
      expect(screen.queryByText("登记发票")).not.toBeInTheDocument();
    }
  });

  it.each(["/invoices", "/receipts"])("denies finance route %s without finance viewing permission", async (path) => {
    window.history.replaceState(null, "", path);
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized : pmCapabilities,
      response: new Response(),
    }));
    renderApp();
    await screen.findByText("对象不存在或当前账号无权访问");
    expect(get.mock.calls.some(([requestPath]) => String(requestPath).includes("/settlement/"))).toBe(false);
  });

  it.each([
    ["/external-people", "外部人员库", "/api/v1/annotation-projects/external-people"],
    ["/external-people/3", "外部张三", "/api/v1/annotation-projects/external-people/{subject_id}"],
  ])("loads external people route %s with explicit external people and project viewing permissions", async (path, title, endpoint) => {
    window.history.replaceState(null, "", path);
    const person = {
      id: 3, subject_code: "EXT0003", display_name: "外部张三", identity_status: "UNVERIFIED",
      version: 1, projects: [], sources: [], facts: [], fact_count: 0,
      first_work_date: null, last_work_date: null, can_manage: false,
    };
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized
        : requestPath.endsWith("/capabilities") ? {
          ...pmCapabilities, permissions_mode: "GRANULAR",
          operations: { "annotation.view_project": true, "annotation.view_external_people": true, "annotation.manage_external_people": false },
        }
          : requestPath.endsWith("/{subject_id}") ? person : { count: 0, items: [] },
      response: new Response(null, { status: 200 }),
    }));
    renderApp();
    expect(path === "/external-people"
      ? await screen.findByLabelText(title, {}, { timeout: 5_000 })
      : await screen.findByRole("heading", { name: title }, { timeout: 5_000 })).toBeInTheDocument();
    await waitFor(() => expect(get).toHaveBeenCalledWith(endpoint, expect.any(Object)));
    expect(screen.queryByRole("button", { name: "核实身份" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "关联档案" })).not.toBeInTheDocument();
    expect(screen.queryByText("对象不存在或当前账号无权访问")).not.toBeInTheDocument();
  });

  it.each(["/external-people", "/external-people/3"])("denies external people route %s without project viewing permission", async (path) => {
    window.history.replaceState(null, "", path);
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized : {
        ...pmCapabilities, permissions_mode: "GRANULAR",
        operations: { "annotation.view_project": false, "annotation.manage_external_people": true },
      },
      response: new Response(null, { status: 200 }),
    }));
    renderApp();
    await screen.findByText("对象不存在或当前账号无权访问");
    expect(get.mock.calls.some(([requestPath]) => String(requestPath).includes("/external-people"))).toBe(false);
  });

  it("loads quotation aggregates using the dedicated quotation contract", async () => {
    window.history.replaceState(null, "", "/quotations");
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized
        : requestPath === "/api/v1/annotation-projects/quotations" ? { count: 0, summary: {}, items: [] }
          : pmCapabilities,
      response: new Response(null, { status: 200 }),
    }));
    renderApp();
    expect(await screen.findByRole("region", { name: "报价管理" }, { timeout: 10_000 })).toBeInTheDocument();
    await waitFor(() => expect(get).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/quotations",
      expect.objectContaining({ params: { query: { search: "", offset: 0, limit: 20 } } }),
    ));
  });

  it("updates the ledger page and selected stage when browser history changes", async () => {
    window.history.replaceState(null, "", "/quotations");
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized
        : requestPath.endsWith("/capabilities") ? { ...pmCapabilities, can_view_settlement: true, finance_fields: { invoice: fullFinanceAccess("invoice") } }
          : { count: 0, items: [] },
      response: new Response(null, { status: 200 }),
    }));
    renderApp();
    expect(await screen.findByRole("region", { name: "报价管理" }, { timeout: 10_000 })).toBeInTheDocument();

    window.history.pushState(null, "", "/invoices");
    fireEvent.popState(window);
    expect(await screen.findByRole("tab", { name: "开票申请" })).toHaveAttribute("aria-selected", "true");
    const desktop = screen.getByRole("navigation", { name: "主要导航" });
    expect(within(desktop).getByRole("menuitem", { name: "开票" })).toHaveClass("ant-menu-item-selected");

    window.history.replaceState(null, "", "/quotations");
    fireEvent.popState(window);
    expect(await screen.findByRole("region", { name: "报价管理" })).toBeInTheDocument();
    expect(within(desktop).getByRole("menuitem", { name: "报价管理" })).toHaveClass("ant-menu-item-selected");
  });

  it("does not expose the shell when SSO is not configured", async () => {
    get.mockResolvedValue({
      data: {
        authenticated: false,
        sso_enabled: false,
        configured: false,
        user: null,
      },
      response: new Response(),
    });
    renderApp();
    expect(await screen.findByText("飞书登录暂未开放")).toBeInTheDocument();
    expect(screen.queryByText("我的账号")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "使用飞书登录" }),
    ).not.toBeInTheDocument();
  });

  it("offers configured Feishu login without a password form", async () => {
    get.mockResolvedValue({
      data: {
        authenticated: false,
        sso_enabled: true,
        configured: true,
        user: null,
      },
      response: new Response(),
    });
    renderApp();
    expect(
      await screen.findByRole("button", { name: "使用飞书登录" }),
    ).toBeEnabled();
    expect(
      screen.queryByRole("button", { name: /重新检查登录状态/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/正在检查登录状态/)).not.toBeInTheDocument();
    expect(document.querySelector("input[type=password]")).toBeNull();
  });

  it("keeps the shell when server logout fails", async () => {
    post.mockRejectedValue(new Error("network"));
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "测试员工的个人菜单" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "退出登录" }));
    expect(await screen.findByText("退出未完成，请重试。")).toBeInTheDocument();
    expect(screen.getByText("测试员工")).toBeInTheDocument();
  });

  it("clears identity only after successful logout", async () => {
    post.mockResolvedValue({ response: new Response() });
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "测试员工的个人菜单" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "退出登录" }));
    await waitFor(() =>
      expect(screen.queryByText("测试员工")).not.toBeInTheDocument(),
    );
    expect(
      await screen.findByRole("button", { name: "使用飞书登录" }),
    ).toBeEnabled();
  });
});

it.each(["/customers?source=bookmark#list", "/finance/customers"])("opens top-level customer management from %s", async (path) => {
  window.history.replaceState(null, "", path);
  get.mockImplementation((endpoint: string) => Promise.resolve({
    response: new Response(),
    data: endpoint.endsWith("/session") ? authorized
      : endpoint.endsWith("/capabilities") ? { ...pmCapabilities, can_view_projects: false, manage_customers: true }
      : endpoint.endsWith("/count") ? { count: 0 } : { count: 0, items: [] },
  }));
  renderApp();
  // The viewport-locked list template hides the page heading but keeps the named page region.
  await waitFor(() => expect(screen.getByRole("region", { name: "客户管理" })).toBeVisible());
  expect(window.location.pathname).toBe("/finance/customers");
  if (path.startsWith("/customers")) {
    expect(window.location.search).toBe("?source=bookmark");
    expect(window.location.hash).toBe("#list");
  }
  expect(document.querySelector(".erp-breadcrumbs")?.textContent).not.toContain("财务");
  expect(document.querySelector(".erp-breadcrumbs")?.textContent).toContain("客户管理");
  await waitFor(() => expect(get.mock.calls.some(([endpoint]) => endpoint === "/api/v1/annotation-projects/customers")).toBe(true));
});

it("denies the finance customer route without customer or project-summary permission", async () => {
  window.history.replaceState(null, "", "/finance/customers");
  get.mockImplementation((endpoint: string) => Promise.resolve({
    response: new Response(),
    data: endpoint.endsWith("/session") ? authorized
      : endpoint.endsWith("/capabilities") ? { ...pmCapabilities, can_view_projects: false } : { count: 0, items: [] },
  }));
  renderApp();
  expect(await screen.findByText("对象不存在或当前账号无权访问")).toBeInTheDocument();
  expect(get.mock.calls.some(([endpoint]) => endpoint === "/api/v1/annotation-projects/customers")).toBe(false);
});

it("opens a customer detail deep link and returns through its top-level breadcrumb", async () => {
  window.history.replaceState(null, "", "/finance/customers/7");
  get.mockImplementation((endpoint: string) => Promise.resolve({ response: new Response(), data:
    endpoint.endsWith("/session") ? authorized
      : endpoint.endsWith("/capabilities") ? { ...pmCapabilities, manage_customers: true }
      : endpoint.endsWith("/customers/{customer_id}") ? withFinanceFields({ customer_id: 7, customer_code: "KH7", customer_name: "详情客户", customer_full_name: "", taxpayer_id: "", payment_terms_days: null, status: "ACTIVE" }, "customer")
      : { count: 0, items: [] },
  }));
  renderApp();
  expect(await screen.findByRole("heading", { name: "详情客户" })).toBeVisible();
  expect(document.querySelector(".erp-breadcrumbs")?.textContent).toContain("客户详情");
  expect(document.querySelector(".erp-breadcrumbs")?.textContent).not.toContain("财务");
  fireEvent.click(within(document.querySelector(".erp-breadcrumbs") as HTMLElement).getByRole("link", { name: "客户管理" }));
  await waitFor(() => expect(window.location.pathname).toBe("/finance/customers"));
});

it.each(['status', 'project', 'invoice', 'workspace', 'keyword', 'amount'])('gates the pending invoice deep link independently of %s access', async missing => {
  await import('../features/todos/TodoPage');
  window.history.replaceState(null, '', '/todos?todo_category=INVOICE&invoice_todo_search=合成');
  const fields = fullFinanceAccess('invoice');
  const limited = { read: 'masked' as const, editable: false, exportable: false };
  if (missing === 'status') fields.status = limited;
  if (missing === 'keyword') fields.project_code = limited;
  if (missing === 'amount') fields.amount = { ...limited, read: 'hidden' };
  get.mockImplementation(async (path: string) => ({ response: new Response(), data: path.endsWith('/session') ? authorized
    : path === '/api/v1/annotation-projects/capabilities' ? { ...pmCapabilities, permissions_mode: 'GRANULAR', finance_access: missing !== 'workspace', operations: { 'annotation.view_project': missing !== 'project', 'annotation.view_settlement_invoice': missing !== 'invoice' }, finance_fields: { invoice: fields } }
    : { count: 0, items: [] } }));
  renderApp();
  const requests = () => get.mock.calls.filter(([, options]) => options?.params?.query?.category === 'INVOICE_PENDING');
  if (['keyword', 'amount'].includes(missing)) {
    await screen.findByRole('table', { name: '待开票申请' });
    expect(requests().length).toBeGreaterThan(0);
    expect(requests().every(([, options]) => options.params.query.search === (missing === 'keyword' ? undefined : '合成'))).toBe(true);
    expect(Boolean(screen.queryByRole('searchbox', { name: '搜索待开票' }))).toBe(missing === 'amount');
  } else {
    await screen.findByText(/当前账号无法查看待开票/);
    expect(screen.queryByRole('tab', { name: '待开票' })).not.toBeInTheDocument();
    expect(requests()).toHaveLength(0);
  }
});

it.each(['keyword revoked', 'list revoked', 'access retained'])('waits for refreshed invoice permissions before replaying a keyword (%s)', async change => {
  await import('../features/todos/TodoPage');
  window.history.replaceState(null, '', '/todos?todo_category=INVOICE&invoice_todo_search=合成');
  const fields = fullFinanceAccess('invoice');
  const caps = { ...pmCapabilities, permissions_mode: 'GRANULAR', finance_access: true, operations: { 'annotation.view_project': true, 'annotation.view_settlement_invoice': true } };
  const refreshed = { ...fields };
  if (change === 'keyword revoked') refreshed.customer_name = { ...fields.customer_name, read: 'hidden' };
  if (change === 'list revoked') refreshed.status = { ...fields.status, read: 'hidden' };
  let invoiceAccess = Promise.resolve(fields);
  get.mockImplementation(async (path: string) => {
    if (path === '/api/v1/annotation-projects/capabilities') {
      return { response: new Response(), data: { ...caps, finance_fields: { invoice: await invoiceAccess } } };
    }
    return { response: new Response(), data: path.endsWith('/session') ? authorized : { count: 0, items: [] } };
  });
  renderApp();
  await screen.findByRole('table', { name: '待开票申请' });
  const searches = () => get.mock.calls.filter(([, options]) => options?.params?.query?.category === 'INVOICE_PENDING').map(([, options]) => options.params.query.search);
  expect(searches()).toEqual(['合成']);
  let finish!: (permissions: typeof fields) => void;
  invoiceAccess = new Promise(resolve => { finish = resolve; });
  await act(async () => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(searches()).toEqual(['合成']);
  expect(screen.queryByRole('table', { name: '待开票申请' })).not.toBeInTheDocument();
  await act(async () => { finish(refreshed); await invoiceAccess; });
  if (change === 'list revoked') {
    await screen.findByText(/当前账号无法查看待开票/);
    expect(searches()).toEqual(['合成']);
  } else {
    await screen.findByRole('table', { name: '待开票申请' });
    expect(searches()).toEqual(['合成', change === 'access retained' ? '合成' : undefined]);
    expect(Boolean(screen.queryByRole('searchbox', { name: '搜索待开票' }))).toBe(change === 'access retained');
  }
});

it("navigates from an actual finance todo click to its billing request", async () => {
  // This verifies the todo-to-record navigation, not cold Vite chunk transformation time.
  await import("../features/todos/TodoPage");
  window.history.replaceState(null, "", "/todos");
  const row = {
    ...invoiceWorkFixture, id: 9, project_id: 12, project_code: "P12", project_name: "项目", kind: "ACCEPTANCE_BILLING_FINANCE",
    title: "验收开票 · 2610000001", status: "OPEN", created_at: "2026-10-23T10:00:00Z",
    completed_at: null, target_url: "/invoices?billing_request_id=7", acceptance_task: true,
    total_amount: "0.00", current_target_total_amount: "0.00", member_count: 1,
    members: [{ ...invoiceWorkFixture.members[0], billing_request_id: 7, project_code: "P12", project_name: "项目", acceptance_no: "2610000001", customer_name: "客户", amount: "0.00", current_target_amount: "0.00" }],
  };
  const request = { id: 7, project_id: 12, project_code: "P12", project_name: "项目", customer_name: "客户", pm_name: "PM", batch_id: 8, acceptance_no: "2610000001", amount: "0.00", is_final: false, period_start: "2026-10-01", period_end: "2026-10-07", approved_at: "2026-10-08T00:00:00Z", status: "PENDING", created_at: "2026-10-08T00:00:00Z", completed_at: null, can_complete_zero: true };
  get.mockImplementation((path: string) => Promise.resolve({
    data: path === "/api/v1/iam/session" ? authorized
      : path.endsWith("/capabilities") ? { ...pmCapabilities, permissions_mode: "GRANULAR", finance_fields: { invoice: fullFinanceAccess('invoice') }, operations: { "annotation.view_project": true, "annotation.view_settlement_invoice": true } }
      : path.endsWith("/project-work-items") ? { count: 1, items: [row] }
      : path.endsWith("/billing-requests") ? withFinanceFields({ count: 1, items: [request] }, "invoice")
      : { count: 0, items: [] },
    response: new Response(null, { status: 200 }),
  }));
  renderApp();
  expect(await screen.findByRole("tab", { name: "待我处理" }, { timeout: 10000 })).toHaveAttribute("aria-selected", "true");
  fireEvent.click(await screen.findByRole("tab", { name: "待开票" }));
  const table = await screen.findByRole("table", { name: "待开票申请" });
  const todo = within(table).getByRole("row", { name: /单条验收/ });
  fireEvent.click(within(todo).getByText("项目"));
  expect(await screen.findByRole("region", { name: "开票申请详情" }, { timeout: 10000 })).toBeInTheDocument();
  expect(screen.getByText("2610000001")).toBeInTheDocument();
  expect(window.location.pathname).toBe("/invoices/requests/7");
  expect(new URLSearchParams(window.location.search).get("return_to")).toBe("/todos?todo_category=INVOICE");
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/billing-requests", expect.objectContaining({ params: { query: expect.objectContaining({ billing_request_id: 7 }) } }));
});

it("shows the consistent forbidden state instead of read failure when PM visits /directory-sync directly", async () => {
  window.history.replaceState(null, "", "/directory-sync");
  get.mockImplementation((requestPath: string) => Promise.resolve({
    data: requestPath === "/api/v1/iam/session" ? authorized : pmCapabilities,
    response: new Response(null, { status: 200 }),
  }));
  renderApp();
  await screen.findByText("对象不存在或当前账号无权访问");
  expect(screen.queryByText("读取失败，请重试")).not.toBeInTheDocument();
  expect(get.mock.calls.some(([requestPath]) => String(requestPath).includes("/integrations/feishu/directory/"))).toBe(false);
});

it("blocks unauthorized direct navigation to /recruitment-requests without firing list or options requests", async () => {
  window.history.replaceState(null, "", "/recruitment-requests");
  get.mockImplementation((requestPath: string) => Promise.resolve({
    data: requestPath === "/api/v1/iam/session"
      ? authorized
      : { ...pmCapabilities, permissions_mode: "GRANULAR", operations: { "finance.view": true } },
    response: new Response(null, { status: 200 }),
  }));
  renderApp();
  await screen.findByText("对象不存在或当前账号无权访问");
  expect(screen.queryByRole("search", { name: "招聘提报筛选" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([requestPath]) => String(requestPath).includes("/recruitment-requests"))).toBe(false);
});

it("returns to the default scheduling tab when clicking 在项人员 from /project-people?view=directory while keeping URL filters on other routes", async () => {
  await Promise.all([
    import("../features/personnel-scheduling/ProjectPeoplePage"),
    import("../features/projects/ProjectPersonnelSummary"),
    import("../features/projects/BusinessPages"),
  ]);
  window.history.replaceState(null, "", "/project-people?view=directory");
  get.mockImplementation((requestPath: string) => Promise.resolve({
    data: requestPath === "/api/v1/iam/session"
      ? authorized
      : requestPath.endsWith("/capabilities")
        ? { ...pmCapabilities, permissions_mode: "GRANULAR", operations: { "annotation.view_project": true, "annotation.read_personnel_schedule": true } }
        : requestPath.endsWith("/scheduling/workspace")
          ? { projects: [], reviews: 0 }
          : { count: 0, total: 0, people_count: 0, items: [] },
    response: new Response(null, { status: 200 }),
  }));
  renderApp();
  const directoryTab = await screen.findByRole("tab", { name: "项目人员名册" }, { timeout: 10_000 });
  expect(directoryTab).toHaveAttribute("aria-selected", "true");
  const sidebar = within(screen.getByRole("navigation", { name: "主要导航" }));
  fireEvent.click(sidebar.getByRole("menuitem", { name: "在项人员" }));
  await waitFor(() => expect(window.location.pathname + window.location.search).toBe("/project-people"));
  expect(await screen.findByRole("tab", { name: "人员调配" })).toHaveAttribute("aria-selected", "true");

  fireEvent.click(sidebar.getByText("项目中心"));
  fireEvent.click(await sidebar.findByRole("menuitem", { name: "项目主库" }));
  await waitFor(() => expect(window.location.pathname).toBe("/projects"));
  window.history.replaceState(window.history.state, "", "/projects?status=OPERATING");
  fireEvent.click(sidebar.getByRole("menuitem", { name: "项目主库" }));
  expect(window.location.pathname + window.location.search).toBe("/projects?status=OPERATING");
});

it("keeps MMOS / 立项申请 / 直接立项 breadcrumb across main/subproject toggle and historical /projects/new entry", async () => {
  await Promise.all([
    import("../features/projects/BusinessPages"),
    import("../features/projects/ApplicationList"),
    import("../features/projects/UnifiedApplication"),
  ]);
  const unifiedPmoCapabilities = {
    ...pmCapabilities,
    permissions_mode: "GRANULAR" as const,
    unified_initiation_enabled: true,
    operations: {
      "annotation.view_project": true,
      "annotation.view_application": true,
      "annotation.assign_application_pm": true,
      "annotation.direct_create_project": true,
      "annotation.create_subproject": true,
    },
  };
  get.mockImplementation((requestPath: string) => Promise.resolve({
    data: requestPath === "/api/v1/iam/session"
      ? authorized
      : requestPath.endsWith("/capabilities")
        ? unifiedPmoCapabilities
        : requestPath.endsWith("/applications/summary")
          ? { visible: 0, pending: 0, my_drafts: 0, my_returned: 0 }
          : requestPath.endsWith("/applications/candidates")
            ? { count: 0, can_claim: false, items: [] }
            : { count: 0, items: [] },
    response: new Response(null, { status: 200 }),
  }));

  window.history.replaceState(null, "", "/applications");
  const view = renderApp();
  fireEvent.click(await screen.findByRole("button", { name: "发起项目立项申请" }, { timeout: 10_000 }));
  await waitFor(() => expect(window.location.pathname).toBe("/applications/new"));
  expect(await screen.findByRole("heading", { name: "直接立项" }, { timeout: 10_000 })).toBeVisible();

  const breadcrumbNav = document.querySelector(".erp-breadcrumbs") as HTMLElement;
  expect(breadcrumbNav.textContent).toContain("MMOS");
  expect(breadcrumbNav.textContent).toContain("立项申请");
  expect(breadcrumbNav.textContent).toContain("直接立项");
  expect(breadcrumbNav.textContent).not.toContain("主项目立项");
  expect(within(breadcrumbNav).getByRole("link", { name: "MMOS" })).toHaveAttribute("href", "/");
  expect(within(breadcrumbNav).getByRole("link", { name: "立项申请" })).toHaveAttribute("href", "/applications");

  fireEvent.click(screen.getByRole("radio", { name: "子项目" }));
  expect(screen.getByRole("radio", { name: "子项目" })).toBeChecked();
  expect(breadcrumbNav.textContent).toContain("直接立项");
  expect(breadcrumbNav.textContent).not.toContain("主项目立项");

  fireEvent.click(within(breadcrumbNav).getByRole("link", { name: "立项申请" }));
  await waitFor(() => expect(window.location.pathname).toBe("/applications"));

  view.unmount();
  window.history.replaceState(null, "", "/projects/new");
  renderApp();
  expect(await screen.findByRole("heading", { name: "直接立项" }, { timeout: 10_000 })).toBeVisible();
  const aliasBreadcrumbs = document.querySelector(".erp-breadcrumbs") as HTMLElement;
  expect(aliasBreadcrumbs.textContent).toContain("立项申请");
  expect(aliasBreadcrumbs.textContent).toContain("直接立项");
  expect(aliasBreadcrumbs.textContent).not.toContain("主项目立项");
  expect(aliasBreadcrumbs.textContent).not.toContain("创建项目");
});
