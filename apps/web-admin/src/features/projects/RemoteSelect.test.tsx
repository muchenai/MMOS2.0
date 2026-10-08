import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { RemoteSelect } from "./RemoteSelect";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get },
  AUTH_EXPIRED_EVENT: "erp:auth-expired",
}));
function Picker() {
  const [value, setValue] = useState<number>();
  return (
    <RemoteSelect kind="people" id="picker" value={value} onChange={setValue} />
  );
}
it("reaches subsequent option pages and preserves the selected person's label", async () => {
  get.mockImplementation(
    async (
      _path: string,
      { params }: { params: { query: { offset: number; search: string } } },
    ) => ({
      data: {
        count: 40,
        items: [
          {
            id: params.query.offset + 1,
            label: params.query.offset ? "第二页人员" : "第一页人员",
          },
        ],
      },
      response: new Response(),
    }),
  );
  render(<Picker />);
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("第一页人员"));
  fireEvent.click(screen.getByRole("button", { name: "下一页选项" }));
  await waitFor(() =>
    expect(get.mock.calls.at(-1)?.[1].params.query).toEqual({
      search: "",
      offset: 20,
      limit: 20,
    }),
  );
  await screen.findByText("21–21 / 40");
  expect(screen.getByRole("combobox").parentElement).toHaveAttribute("title", "第一页人员");
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("第二页人员"));
  expect(screen.getAllByText("第二页人员").length).toBeGreaterThan(0);
});

it("omits an excluded person from supervisor choices", async () => {
  get.mockResolvedValue({ data: { count: 2, items: [{ person_id: 7, employee_no: "E007", name: "本人" }, { person_id: 8, employee_no: "E008", name: "主管" }] }, response: new Response() });
  render(<RemoteSelect kind="hrPeople" excludeId={7} />);
  fireEvent.mouseDown(screen.getByRole("combobox"));
  expect(await screen.findByText("E008 · 主管")).toBeInTheDocument();
  expect(screen.queryByText("E007 · 本人")).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/hr/people", expect.objectContaining({ params: { query: { search: "", offset: 0, limit: 20 } } }));
});

it("does not display an unresolved user primary key as a name", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<RemoteSelect kind="users" value={10001} />);
  expect(await screen.findByText("姓名未维护")).toBeInTheDocument();
  expect(screen.queryByText(/10001/)).not.toBeInTheDocument();
});
