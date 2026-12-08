import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { legacyCapabilities } from "../test/fixtures";
import { App } from "./App";
import { AppProviders } from "./AppProviders";
import {
  PRELOAD_RELOAD_STORAGE_KEY,
} from "../shared/runtime/chunkRecovery";

const { get, post, useAuthSessionMock } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  useAuthSessionMock: vi.fn(),
}));

vi.mock("../shared/api/client", () => ({
  erpApi: { GET: get, POST: post },
  AUTH_EXPIRED_EVENT: "erp:auth-expired",
}));

vi.mock("../features/auth/useAuthSession", () => ({
  useAuthSession: useAuthSessionMock,
}));

vi.mock("./AppRoutes", () => ({
  AppRoutes: ({ path }: { path: string }) => {
    if (path === "/quotations") {
      throw new Error("Simulated route render crash");
    }
    return <h1>健康页面: {path}</h1>;
  },
}));

const authorizedSession = {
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

describe("App white-screen recovery", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    window.history.replaceState(null, "", "/quotations");
    useAuthSessionMock.mockReturnValue({
      loading: false,
      session: authorizedSession,
      error: null,
      login: vi.fn(),
      logout: vi.fn(),
      loggingOut: false,
    });
    get.mockImplementation((endpoint: string) =>
      Promise.resolve({
        data: endpoint.endsWith("/capabilities")
          ? {
              ...legacyCapabilities,
              can_view_projects: true,
              can_view_settlement: true,
            }
          : { count: 0, items: [] },
        response: new Response(null, { status: 200 }),
      }),
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("keeps AppShell navigation alive on route error and recovers when switching menu items", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    window.sessionStorage.setItem(
      PRELOAD_RELOAD_STORAGE_KEY,
      JSON.stringify({ path: "/quotations", at: Date.now() }),
    );

    render(
      <AppProviders>
        <App />
      </AppProviders>,
    );

    expect(await screen.findByText("页面加载出现异常")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "主要导航" });
    expect(nav).toBeInTheDocument();

    // Navigating to a healthy menu route remounts the keyed ErrorBoundary and restores rendering.
    fireEvent.click(within(nav).getByRole("menuitem", { name: "需求列表" }));
    expect(await screen.findByRole("heading", { name: "健康页面: /requirements" })).toBeInTheDocument();
    expect(screen.queryByText("页面加载出现异常")).not.toBeInTheDocument();
    expect(window.sessionStorage.getItem(PRELOAD_RELOAD_STORAGE_KEY)).toBeNull();
  });

  it("catches top-level render errors in App without leaving a blank viewport", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    useAuthSessionMock.mockImplementation(() => {
      throw new Error("Unexpected top-level shell failure");
    });

    const { container } = render(
      <AppProviders>
        <App />
      </AppProviders>,
    );

    expect(container.textContent?.trim()).not.toBe("");
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("页面加载出现异常")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /重\s*试/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "刷新页面" })).toBeInTheDocument();
  });
});
