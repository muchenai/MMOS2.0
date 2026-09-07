import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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

function renderApp() {
  return render(
    <AppProviders>
      <App />
    </AppProviders>,
  );
}
beforeEach(() => {
  window.history.replaceState(null, "", "/");
  get.mockReset();
  post.mockReset();
  get.mockResolvedValue({
    data: authorized,
    response: new Response(null, { status: 200 }),
  });
});

describe("App", () => {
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
