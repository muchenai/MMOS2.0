import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { FeishuLoginPage } from "./FeishuLoginPage";
import type { Session } from "./useAuthSession";

const configuredSession: Session = {
  authenticated: false,
  configured: true,
  sso_enabled: true,
  user: null,
};

function renderLogin(
  props: Partial<React.ComponentProps<typeof FeishuLoginPage>> = {},
) {
  const onLogin = props.onLogin ?? vi.fn();
  const result = render(
    <AppProviders>
      <FeishuLoginPage
        loading={false}
        session={configuredSession}
        error=""
        onLogin={onLogin}
        {...props}
      />
    </AppProviders>,
  );
  return { ...result, onLogin };
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
});

afterEach(() => {
  vi.useRealTimers();
});

describe("FeishuLoginPage", () => {
  it("renders the minimalist MMOS 2.0 card without login-status check controls or omitted copy", () => {
    renderLogin();

    expect(screen.getByRole("heading", { name: "MMOS" })).toBeInTheDocument();
    const logo = screen.getByRole("img", { name: "MMOS 标志" });
    expect(logo).toHaveAttribute("src", "/brand/mmos-2.0-icon.svg");
    expect(
      screen.getByRole("button", { name: "使用飞书登录" }),
    ).toBeEnabled();

    expect(
      screen.queryByRole("button", { name: /重新检查登录状态/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/正在检查登录状态/)).not.toBeInTheDocument();
    expect(screen.queryByText("企业经营管理平台")).not.toBeInTheDocument();
    expect(
      screen.queryByText(/请使用企业飞书账号单点登录/),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/企业内部系统/)).not.toBeInTheDocument();
    expect(document.querySelector("input[type=password]")).toBeNull();
  });

  it("prevents duplicate login clicks and resets on pageshow", () => {
    const onLogin = vi.fn();
    renderLogin({ onLogin });

    const button = screen.getByRole("button", { name: "使用飞书登录" });
    fireEvent.click(button);
    expect(onLogin).toHaveBeenCalledTimes(1);
    expect(
      screen.getByRole("button", { name: /正在前往飞书授权/ }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /正在前往飞书授权/ }));
    expect(onLogin).toHaveBeenCalledTimes(1);

    act(() => {
      window.dispatchEvent(new Event("pageshow"));
    });
    expect(
      screen.getByRole("button", { name: "使用飞书登录" }),
    ).toBeEnabled();
  });

  it("keeps initial root bootstrap silent without check-status text and reveals card after grace window", () => {
    vi.useFakeTimers();
    renderLogin({ loading: true, session: null });

    expect(screen.queryByText(/正在检查登录状态/)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "使用飞书登录" }),
    ).not.toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(180);
    });
    expect(
      screen.getByRole("button", { name: "使用飞书登录" }),
    ).toBeEnabled();
  });

  it("shows the login card immediately on /login even while session bootstrap is loading", () => {
    window.history.replaceState(null, "", "/login");
    renderLogin({ loading: true, session: null });

    expect(
      screen.getByRole("button", { name: "使用飞书登录" }),
    ).toBeEnabled();
    expect(screen.queryByText(/正在检查登录状态/)).not.toBeInTheDocument();
  });

  it("displays callback error while keeping Feishu login directly actionable", () => {
    window.history.replaceState(null, "", "/login?error=access_denied");
    const onLogin = vi.fn();
    renderLogin({ onLogin });

    expect(
      screen.getByText("你已取消飞书授权，可以重新登录。"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "使用飞书登录" }));
    expect(onLogin).toHaveBeenCalledTimes(1);
  });

  it("keeps Feishu login actionable when background session check encounters a network error", () => {
    const onLogin = vi.fn();
    renderLogin({
      session: null,
      error: "当前网络连接异常，请直接点击飞书登录或刷新页面重试。",
      onLogin,
    });

    expect(
      screen.getByText("当前网络连接异常，请直接点击飞书登录或刷新页面重试。"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "使用飞书登录" }));
    expect(onLogin).toHaveBeenCalledTimes(1);
  });

  it("hides login button when server explicitly disables SSO", () => {
    renderLogin({
      session: {
        authenticated: false,
        configured: false,
        sso_enabled: false,
        user: null,
      },
    });

    expect(screen.getByText("飞书登录暂未开放")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "使用飞书登录" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /重新检查登录状态/ }),
    ).not.toBeInTheDocument();
  });
});
