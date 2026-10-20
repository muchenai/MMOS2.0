import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { RemoteSelect } from "./RemoteSelect";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get },
  AUTH_EXPIRED_EVENT: "erp:auth-expired",
}));
function Picker({ initialLabel }: { initialLabel?: string }) {
  const [value, setValue] = useState<number>();
  return (
    <RemoteSelect kind="people" id="picker" value={value} onChange={setValue} initialLabel={initialLabel} />
  );
}
it("searches all candidates without pagination and preserves the selected person's label", async () => {
  get.mockImplementation(
    async (
      _path: string,
      { params }: { params: { query: { offset: number; search: string } } },
    ) => ({
      data: {
        count: 40,
        items: [
          {
            id: params.query.search ? 21 : 1,
            label: params.query.search ? "工号E021人员" : "第一页人员",
          },
        ],
      },
      response: new Response(),
    }),
  );
  render(<Picker initialLabel="原负责人" />);
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("第一页人员"));
  expect(screen.queryByRole("button", { name: "下一页选项" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "上一页选项" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "E021" } });
  await waitFor(() =>
    expect(get.mock.calls.at(-1)?.[1].params.query).toEqual({
      search: "E021",
      offset: 0,
      limit: 20,
    }),
  );
  expect(screen.getByRole("combobox").parentElement).toHaveAttribute("title", "第一页人员");
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("工号E021人员"));
  expect(screen.getAllByText("工号E021人员").length).toBeGreaterThan(0);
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

it.each([undefined, 7])("clears a controlled customer and allows reselection with excludeId=%s", async excludeId => {
  function CustomerPicker() {
    const [value, setValue] = useState<number | undefined>(1);
    return <>
      <RemoteSelect kind="customers" value={value} onChange={setValue} excludeId={excludeId} />
      <output data-testid="selected-customer">{value ?? "未选择"}</output>
    </>;
  }
  get.mockResolvedValue({ data: { count: 2, items: [{ id: 1, label: "客户甲" }, { id: 2, label: "客户乙" }] }, response: new Response() });
  const { container } = render(<CustomerPicker />);
  expect(await screen.findByText("客户甲")).toBeInTheDocument();
  fireEvent.click(container.querySelector(".ant-select-clear")!);
  expect(screen.getByTestId("selected-customer")).toHaveTextContent("未选择");
  expect(screen.queryByText("客户甲")).not.toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("客户乙"));
  expect(screen.getByTestId("selected-customer")).toHaveTextContent("2");
});
