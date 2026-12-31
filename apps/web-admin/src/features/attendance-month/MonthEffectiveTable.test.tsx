import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthEffectiveTable } from "./MonthEffectiveTable";

beforeEach(() => window.history.replaceState({}, "", "/attendance"));
const effective = vi.hoisted(() => vi.fn());
vi.mock("./api", () => ({ monthApi: { effective, effectiveTargets: async () => ({items: [], total: 0}) } }));
it("closes an open editor when the selected month is no longer writable", async () => {
  effective.mockResolvedValue({ total: 1, items: [{ id: 1, version: 1, name: "员工甲", employee_no: "00123456789", can_edit: true, values: {} }] });
  const page = (writable: boolean) => <AppProviders><MonthEffectiveTable monthId={11} ownerName="王PM" month="2026-11" writable={writable} changed={() => {}} /></AppProviders>;
  const view = render(page(true));
  expect(await screen.findByText("00123456789")).toHaveStyle({ whiteSpace: "nowrap" });
  fireEvent.click(await screen.findByRole("button", { name: /修\s*改/ }));
  expect(await screen.findByRole("dialog", { name: "修改本月有效出勤" })).toBeInTheDocument();
  view.rerender(page(false));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "修改本月有效出勤" })).not.toBeInTheDocument());
  view.rerender(page(true));
  expect(screen.queryByRole("dialog", { name: "修改本月有效出勤" })).not.toBeInTheDocument();
});

it("searches the whole month and resets pagination when changing filters", async () => {
  effective.mockResolvedValue({ items: [], total: 25 });
  render(
    <AppProviders>
      <MonthEffectiveTable
        monthId={11}
        ownerName="王PM"
        month="2026-11"
        writable={false}
        changed={() => {}}
      />
    </AppProviders>,
  );
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() =>
    expect(effective).toHaveBeenLastCalledWith(
      11,
      20,
      expect.any(AbortSignal),
      { search: "", target_type: "" },
    ),
  );
  fireEvent.change(screen.getByLabelText("搜索出勤明细"), {
    target: { value: "员工甲" },
  });
  fireEvent.keyDown(screen.getByLabelText("搜索出勤明细"), {
    key: "Enter",
    code: "Enter",
  });
  await waitFor(() =>
    expect(effective).toHaveBeenLastCalledWith(11, 0, expect.any(AbortSignal), {
      search: "员工甲",
      target_type: "",
    }),
  );
  fireEvent.mouseDown(screen.getByLabelText("出勤归集类型"));
  fireEvent.click(
    await screen.findByText("部门 / 交付线", {
      selector: ".ant-select-item-option-content",
    }),
  );
  await waitFor(() =>
    expect(effective).toHaveBeenLastCalledWith(11, 0, expect.any(AbortSignal), {
      search: "员工甲",
      target_type: "DEPARTMENT",
    }),
  );
});

it("removes manual refresh", () => { effective.mockResolvedValue({items: [], total: 0}); render(<AppProviders><MonthEffectiveTable monthId={11} ownerName="PM" month="2026-11" writable={false} changed={() => {}} /></AppProviders>); expect(screen.queryByRole("button", {name: "刷新有效明细"})).not.toBeInTheDocument(); });
