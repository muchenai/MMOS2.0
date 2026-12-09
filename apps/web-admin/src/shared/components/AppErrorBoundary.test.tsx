import { useState, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { AppErrorBoundary } from "./AppErrorBoundary";

function Boom({ error }: { error: Error }): ReactNode {
  throw error;
}

describe("AppErrorBoundary", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders friendly fallback with retry and reload on render error, and recovers on retry", () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const reload = vi.fn();
    let shouldThrow = true;

    function FlakyChild() {
      if (shouldThrow) throw new Error("unexpected render crash");
      return <div>正常内容</div>;
    }

    render(
      <AppErrorBoundary onReload={reload}>
        <FlakyChild />
      </AppErrorBoundary>,
    );

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("页面加载出现异常")).toBeInTheDocument();
    expect(errorSpy).toHaveBeenCalled();

    shouldThrow = false;
    fireEvent.click(screen.getByRole("button", { name: /重\s*试/ }));
    expect(screen.getByText("正常内容")).toBeInTheDocument();

    shouldThrow = true;
    render(
      <AppErrorBoundary onReload={reload}>
        <FlakyChild />
      </AppErrorBoundary>,
    );
    fireEvent.click(screen.getAllByRole("button", { name: "刷新页面" })[0]);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("distinguishes stale chunk errors and offers immediate refresh action", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const reload = vi.fn();
    const reloadForStaleChunk = vi.fn(() => false);

    render(
      <AppErrorBoundary onReload={reload} reloadForStaleChunk={reloadForStaleChunk}>
        <Boom error={new TypeError("Failed to fetch dynamically imported module: /assets/Chunk.js")} />
      </AppErrorBoundary>,
    );

    expect(reloadForStaleChunk).toHaveBeenCalledTimes(1);
    expect(screen.getByText("系统已更新，请刷新页面获取最新版本")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "立即刷新" }));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("recovers automatically when keyed by route path", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);

    const { rerender } = render(
      <AppErrorBoundary key="/broken">
        <Boom error={new Error("route crash")} />
      </AppErrorBoundary>,
    );

    expect(screen.getByText("页面加载出现异常")).toBeInTheDocument();

    rerender(
      <AppErrorBoundary key="/healthy">
        <div>已切换至正常路由</div>
      </AppErrorBoundary>,
    );

    expect(screen.queryByText("页面加载出现异常")).not.toBeInTheDocument();
    expect(screen.getByText("已切换至正常路由")).toBeInTheDocument();
  });

  it("recovers on resetKey change without unmounting healthy children", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    let mounts = 0;

    function HealthyCounter({ label }: { label: string }) {
      const [id] = useState(() => ++mounts);
      return <div>{`${label}#${id}`}</div>;
    }

    const { rerender } = render(
      <AppErrorBoundary resetKey="/hr/onboarding">
        <HealthyCounter label="list" />
      </AppErrorBoundary>,
    );
    expect(screen.getByText("list#1")).toBeInTheDocument();

    rerender(
      <AppErrorBoundary resetKey="/hr/onboarding/5">
        <HealthyCounter label="drawer" />
      </AppErrorBoundary>,
    );
    expect(screen.getByText("drawer#1")).toBeInTheDocument();
    expect(mounts).toBe(1);

    rerender(
      <AppErrorBoundary resetKey="/broken">
        <Boom error={new Error("route crash")} />
      </AppErrorBoundary>,
    );
    expect(screen.getByText("页面加载出现异常")).toBeInTheDocument();

    rerender(
      <AppErrorBoundary resetKey="/recovered">
        <div>已恢复正常路由</div>
      </AppErrorBoundary>,
    );
    expect(screen.queryByText("页面加载出现异常")).not.toBeInTheDocument();
    expect(screen.getByText("已恢复正常路由")).toBeInTheDocument();
  });
});
