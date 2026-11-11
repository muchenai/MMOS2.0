import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ApiError } from "./api";
import { ResourceState } from "./ResourceState";

it("shows loading while a resource has no response", () => {
  render(<ResourceState reload={vi.fn()} />);
  expect(screen.getByLabelText("正在加载")).toHaveAttribute("aria-busy", "true");
});

it("distinguishes expired login from an object permission denial without retrying", () => {
  const reload = vi.fn();
  render(<ResourceState error={new ApiError(401, "private server detail")} reload={reload} />);
  expect(screen.getByText("登录已失效，请重新登录。完成登录后再打开此页面。")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /重\s*试/ })).not.toBeInTheDocument();
  expect(screen.queryByText("private server detail")).not.toBeInTheDocument();
  expect(reload).not.toHaveBeenCalled();
});

it.each([403, 404])("clears forbidden or missing object information for %s and retries only on request", status => {
  const reload = vi.fn();
  render(<ResourceState error={new ApiError(status, "private record name")} reload={reload} />);
  expect(screen.getByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.queryByText("private record name")).not.toBeInTheDocument();
  expect(reload).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: /重\s*试/ }));
  expect(reload).toHaveBeenCalledTimes(1);
});

it("explains conflict and offers a refresh instead of repeating a failed mutation", () => {
  const reload = vi.fn();
  render(<ResourceState error={new ApiError(409, "version mismatch")} reload={reload} />);
  expect(screen.getByText("数据已更新，请刷新后重试")).toBeInTheDocument();
  expect(reload).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "刷新数据" }));
  expect(reload).toHaveBeenCalledTimes(1);
});

it("allows explicit retry after a network failure", () => {
  const reload = vi.fn();
  render(<ResourceState error={new Error("网络暂不可用")} reload={reload} />);
  expect(screen.getByText("网络暂不可用")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /重\s*试/ }));
  expect(reload).toHaveBeenCalledTimes(1);
});
