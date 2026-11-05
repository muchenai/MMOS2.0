import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthEffectiveTable } from "./MonthEffectiveTable";

const effective = vi.hoisted(() => vi.fn());
vi.mock("./api", () => ({ monthApi: { effective } }));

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
