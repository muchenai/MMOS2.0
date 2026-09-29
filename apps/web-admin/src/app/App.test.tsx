import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
  can_view_projects: true,
  can_edit_projects: true,
  manage_all_projects: false,
  manage_customers: false,
  manage_people: false,
  manage_person_links: false,
  person_id: 7,
};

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
  it("keeps the signed-in shell on refresh while session revalidates", () => {
    sessionStorage.setItem("erp.session", JSON.stringify(authorized));
    get.mockReturnValue(new Promise(() => {}));
    renderApp();
    expect(screen.getByText("测试员工")).toBeInTheDocument();
    expect(screen.queryByText("正在检查登录状态")).not.toBeInTheDocument();
  });

  it("renders the architecture baseline after authentication", async () => {
    window.history.replaceState(null, "", "/system");
    renderApp();
    expect(
      await screen.findByText("为单人开发收敛的企业经营管理 ERP"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("为单人开发收敛的企业经营管理 ERP"),
    ).toBeInTheDocument();
    expect(screen.queryByText("agent-service")).not.toBeInTheDocument();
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

    expect(
      await screen.findByRole(
        "heading",
        { name: "需求列表" },
        { timeout: 5_000 },
      ),
    ).toBeInTheDocument();
  });

  it("navigates from the create requirement breadcrumb to its parent list", async () => {
    window.history.replaceState(null, "", "/requirements/new");
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized
        : requestPath === "/api/v1/annotation-projects/capabilities"
          ? { ...pmCapabilities, manage_all_projects: true }
          : { count: 0, items: [] },
      response: new Response(null, { status: 200 }),
    }));
    renderApp();

    const breadcrumb = await screen.findByRole("navigation", { name: "当前位置" });
    expect(await within(breadcrumb).findByText("创建需求")).toHaveAttribute("aria-current", "page");
    fireEvent.click(within(breadcrumb).getByRole("link", { name: "需求列表" }));
    expect(window.location.pathname).toBe("/requirements");
    expect(await screen.findByRole("heading", { name: "需求列表" })).toBeInTheDocument();
    expect(within(breadcrumb).getByText("需求列表")).toHaveAttribute("aria-current", "page");
    const desktop = screen.getByRole("navigation", { name: "主要导航" });
    expect(within(desktop).getByRole("menuitem", { name: "需求列表" })).toHaveClass("ant-menu-item-selected");
  }, 30_000);

  it("updates breadcrumb hierarchy when history changes from requirement detail to projects", async () => {
    window.history.replaceState(null, "", "/requirements/9");
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized
        : requestPath === "/api/v1/annotation-projects/capabilities" ? pmCapabilities
          : requestPath === "/api/v1/annotation-projects/requirements/9"
            ? { id: 9, name: "测试需求", version: 1, customer_id: 1, status: "DRAFT" }
            : { count: 0, items: [] },
      response: new Response(null, { status: 200 }),
    }));
    renderApp();

    const breadcrumb = await screen.findByRole("navigation", { name: "当前位置" });
    expect(await within(breadcrumb).findByRole("link", { name: "需求列表" })).toHaveAttribute("href", "/requirements");
    expect(within(breadcrumb).getByText("需求详情")).toHaveAttribute("aria-current", "page");

    window.history.pushState(null, "", "/projects");
    fireEvent.popState(window);
    expect(await within(breadcrumb).findByText("项目主库")).toHaveAttribute("aria-current", "page");
    expect(within(breadcrumb).queryByRole("link", { name: "需求列表" })).not.toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "项目主库" })).toBeInTheDocument();
    const desktop = screen.getByRole("navigation", { name: "主要导航" });
    expect(within(desktop).getByRole("menuitem", { name: "项目主库" })).toHaveClass("ant-menu-item-selected");
  });

  it.each([
    ["/acceptances", "验收管理"],
    ["/invoices", "开票管理"],
  ])("shows only an empty reserved stage at %s", async (path, title) => {
    window.history.replaceState(null, "", path);
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized : pmCapabilities,
      response: new Response(null, { status: 200 }),
    }));
    renderApp();

    expect(
      await screen.findByRole("heading", { name: title }, { timeout: 5_000 }),
    ).toBeInTheDocument();
    const main = screen.getByRole("main");
    expect(main.querySelector(".ant-empty")).toBeInTheDocument();
    expect(within(main).queryByRole("button")).not.toBeInTheDocument();
    expect(get.mock.calls.map(([requestPath]) => requestPath)).toEqual([
      "/api/v1/iam/session",
      "/api/v1/annotation-projects/capabilities",
      "/api/v1/approvals/todos/count",
    ]);
  });

  it("loads quoting projects in the quotation stage", async () => {
    window.history.replaceState(null, "", "/quotations");
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized
        : requestPath === "/api/v1/annotation-projects/projects" ? { count: 0, items: [] }
          : pmCapabilities,
      response: new Response(null, { status: 200 }),
    }));
    renderApp();
    expect(await screen.findByRole("heading", { name: "报价管理" }, { timeout: 10_000 })).toBeInTheDocument();
    await waitFor(() => expect(get).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/projects",
      expect.objectContaining({ params: { query: expect.objectContaining({ status: "QUOTING" }) } }),
    ));
  });

  it("updates the reserved page and selected stage when browser history changes", async () => {
    window.history.replaceState(null, "", "/quotations");
    get.mockImplementation((requestPath: string) => Promise.resolve({
      data: requestPath === "/api/v1/iam/session" ? authorized
        : requestPath === "/api/v1/annotation-projects/projects" ? { count: 0, items: [] }
          : pmCapabilities,
      response: new Response(null, { status: 200 }),
    }));
    renderApp();
    expect(await screen.findByRole("heading", { name: "报价管理" }, { timeout: 10_000 })).toBeInTheDocument();

    window.history.pushState(null, "", "/invoices");
    fireEvent.popState(window);
    expect(await screen.findByRole("heading", { name: "开票管理" })).toBeInTheDocument();
    const desktop = screen.getByRole("navigation", { name: "主要导航" });
    expect(within(desktop).getByRole("menuitem", { name: "开票管理" })).toHaveClass("ant-menu-item-selected");

    window.history.replaceState(null, "", "/quotations");
    fireEvent.popState(window);
    expect(await screen.findByRole("heading", { name: "报价管理" })).toBeInTheDocument();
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
    expect(document.querySelector("input[type=password]")).toBeNull();
  });

  it("keeps the shell when server logout fails", async () => {
    post.mockRejectedValue(new Error("network"));
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: /退出/ }));
    expect(await screen.findByText("退出未完成，请重试。")).toBeInTheDocument();
    expect(screen.getByText("测试员工")).toBeInTheDocument();
  });

  it("clears identity only after successful logout", async () => {
    post.mockResolvedValue({ response: new Response() });
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: /退出/ }));
    await waitFor(() =>
      expect(screen.queryByText("测试员工")).not.toBeInTheDocument(),
    );
    expect(
      await screen.findByRole("button", { name: "使用飞书登录" }),
    ).toBeEnabled();
  });
});
