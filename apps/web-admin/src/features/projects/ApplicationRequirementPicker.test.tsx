import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationRequirementPicker } from "./ApplicationRequirementPicker";
import { ApiError } from "./api";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { availableRequirements, claimRequirement } = vi.hoisted(() => ({ availableRequirements: vi.fn(), claimRequirement: vi.fn() }));
vi.mock("./api", async importOriginal => ({ ...await importOriginal<typeof import("./api")>(), api: { availableRequirements, claimRequirement } }));
const row = { id: 12, version: 3, requirement_code: "REQ-012", name: "文本评估需求", customer_name: "测试客户", business_type: "标注", status: "AVAILABLE", can_claim: true };

beforeEach(() => {
  vi.resetAllMocks();
  availableRequirements.mockResolvedValue({ count: 1, items: [row] });
  claimRequirement.mockResolvedValue({ id: 29 });
});

it("creates only a draft after explicit selection and continues to the existing form", async () => {
  const navigate = vi.fn();
  render(<ApplicationRequirementPicker navigate={navigate} onClose={vi.fn()} />);
  await screen.findByText("文本评估需求");
  const next = screen.getByRole("button", { name: "下一步，填写申请" });
  expect(next).toBeDisabled();
  fireEvent.click(screen.getByRole("radio"));
  expect(claimRequirement).not.toHaveBeenCalled();
  fireEvent.click(next);
  fireEvent.click(next);
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/29"));
  expect(claimRequirement).toHaveBeenCalledExactlyOnceWith(12, 3, expect.any(String));
});

it("cancels selection without claiming a requirement", async () => {
  const close = vi.fn();
  render(<ApplicationRequirementPicker navigate={vi.fn()} onClose={close} />);
  fireEvent.click(await screen.findByRole("radio"));
  fireEvent.click(screen.getByRole("button", { name: /取\s*消/ }));
  expect(close).toHaveBeenCalledTimes(1);
  expect(claimRequirement).not.toHaveBeenCalled();
});

it("supports server search and pagination and clears old selection", async () => {
  availableRequirements.mockResolvedValue({ count: 21, items: [row] });
  render(<ApplicationRequirementPicker navigate={vi.fn()} onClose={vi.fn()} />);
  fireEvent.click(await screen.findByRole("radio"));
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await waitFor(() => expect(availableRequirements).toHaveBeenLastCalledWith({ search: "", offset: 20, limit: 20 }, expect.any(AbortSignal)));
  expect(screen.getByRole("button", { name: "下一步，填写申请" })).toBeDisabled();
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索可申请需求" }), { target: { value: "REQ-012" } });
  fireEvent.keyDown(screen.getByRole("searchbox", { name: "搜索可申请需求" }), { key: "Enter", code: "Enter" });
  await waitFor(() => expect(availableRequirements).toHaveBeenLastCalledWith({ search: "REQ-012", offset: 0, limit: 20 }, expect.any(AbortSignal)));
});

it("keeps the same idempotency key on a network retry", async () => {
  claimRequirement.mockRejectedValueOnce(new Error("网络中断"));
  render(<ApplicationRequirementPicker navigate={vi.fn()} onClose={vi.fn()} />);
  fireEvent.click(await screen.findByRole("radio"));
  fireEvent.click(screen.getByRole("button", { name: "下一步，填写申请" }));
  await screen.findByText("网络中断");
  fireEvent.click(screen.getByRole("button", { name: "下一步，填写申请" }));
  await waitFor(() => expect(claimRequirement).toHaveBeenCalledTimes(2));
  expect(claimRequirement.mock.calls[1]).toEqual(claimRequirement.mock.calls[0]);
});

it("reloads unavailable choices after a claim conflict without navigating", async () => {
  claimRequirement.mockRejectedValueOnce(new ApiError(409, "需求已被承接"));
  const navigate = vi.fn();
  render(<ApplicationRequirementPicker navigate={navigate} onClose={vi.fn()} />);
  fireEvent.click(await screen.findByRole("radio"));
  availableRequirements.mockResolvedValue({ count: 0, items: [] });
  fireEvent.click(screen.getByRole("button", { name: "下一步，填写申请" }));
  await screen.findByText(/需求已被承接/);
  await screen.findByText("暂无可申请需求");
  expect(screen.getByRole("button", { name: "下一步，填写申请" })).toBeDisabled();
  expect(navigate).not.toHaveBeenCalled();
});

it("disables choices without row permission and clears them when access is revoked", async () => {
  availableRequirements.mockResolvedValue({ count: 1, items: [{ ...row, can_claim: false }] });
  render(<ApplicationRequirementPicker navigate={vi.fn()} onClose={vi.fn()} />);
  expect(await screen.findByRole("radio")).toBeDisabled();
  availableRequirements.mockRejectedValue(new ApiError(403, "权限已撤销"));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByText("文本评估需求")).not.toBeInTheDocument());
  expect(screen.getByRole("button", { name: "下一步，填写申请" })).toBeDisabled();
});
