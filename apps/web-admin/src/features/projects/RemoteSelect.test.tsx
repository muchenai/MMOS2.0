import { useState } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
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

it("browses all 71 parent options while preserving a selection and resets search to page one", async () => {
  function Parents() {
    const [value, setValue] = useState<number>();
    return <RemoteSelect kind="parents" paginated value={value} onChange={setValue} />;
  }
  get.mockImplementation(async (_path: string, { params }: { params: { query: { search: string; offset: number; limit: number } } }) => ({
    data: { count: params.query.search ? 1 : 71, items: Array.from({ length: params.query.search ? 1 : Math.min(20, 71 - params.query.offset) }, (_, i) => ({ id: params.query.offset + i + 1, label: params.query.search ? "搜索结果完整名称" : `主项目完整名称${params.query.offset + i + 1}` })) }, response: new Response(),
  }));
  render(<Parents />);
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("主项目完整名称1"));
  fireEvent.mouseDown(screen.getByRole("combobox"));
  for (const offset of [20, 40, 60]) {
    const next = screen.getByRole("button", { name: "下一页选项" });
    expect(next.closest(".ant-select-dropdown")).not.toBeNull();
    fireEvent.mouseDown(next);
    fireEvent.click(next);
    await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.offset).toBe(offset));
    await waitFor(() => expect(screen.getByRole("combobox").parentElement).toHaveAttribute("title", "主项目完整名称1"));
    await waitFor(() => expect(screen.getByRole("button", { name: "上一页选项" })).toBeEnabled());
  }
  expect(screen.getByRole("button", { name: "下一页选项" })).toBeDisabled();
  fireEvent.click(await screen.findByText("主项目完整名称61"));
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "搜索" } });
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query).toEqual({ search: "搜索", offset: 0, limit: 20 }));
  await waitFor(() => expect(screen.getByRole("button", { name: "上一页选项" })).toBeDisabled());
  expect(screen.getByRole("combobox").parentElement).toHaveAttribute("title", "主项目完整名称61");
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("搜索结果完整名称"));
  expect(screen.getByRole("combobox").parentElement).toHaveAttribute("title", "搜索结果完整名称");
});


it("aborts obsolete paginated searches and ignores their late responses", async () => {
  type Page = { count: number; items: { id: number; label: string }[] };
  const requests: { search: string; signal: AbortSignal; finish: (page: Page) => void }[] = [];
  const loader = vi.fn((_kind: unknown, query: { search: string }, signal: AbortSignal) => new Promise<Page>(finish => requests.push({ search: query.search, signal, finish })));
  render(<RemoteSelect kind="parents" paginated loadOptions={loader} />);
  await waitFor(() => expect(requests).toHaveLength(1));
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "新搜索" } });
  await waitFor(() => expect(requests.at(-1)?.search).toBe("新搜索"));
  expect(requests[0].signal.aborted).toBe(true);
  await act(async () => requests.at(-1)!.finish({ count: 1, items: [{ id: 2, label: "当前结果" }] }));
  fireEvent.mouseDown(screen.getByRole("combobox"));
  expect(await screen.findByText("当前结果")).toBeInTheDocument();
  await act(async () => requests[0].finish({ count: 71, items: [{ id: 1, label: "旧结果" }] }));
  expect(screen.queryByText("旧结果")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "下一页选项" })).toBeDisabled();
});


it("refreshes the name of a selected parent outside the current page without resetting that page", async () => {
  get.mockImplementation(async (_path: string, { params }: { params: { query: { offset: number } } }) => ({ data: { count: 40, items: [{ id: params.query.offset ? 21 : 1, label: params.query.offset ? "第2页主项目" : "MAIN · 主项目旧名称 · PM" }] }, response: new Response() }));
  const changed = vi.fn();
  const view = render(<RemoteSelect kind="parents" paginated value={1} initialLabel="主项目旧名称" onChange={changed} />);
  await screen.findByText("MAIN · 主项目旧名称 · PM");
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(screen.getByRole("button", { name: "下一页选项" }));
  await screen.findByText("第2页主项目");
  view.rerender(<RemoteSelect kind="parents" paginated value={1} initialLabel="主项目新名称" onChange={changed} />);
  await waitFor(() => expect(screen.getByRole("combobox").parentElement).toHaveAttribute("title", "主项目新名称"));
  expect(screen.queryByText("MAIN · 主项目旧名称 · PM")).not.toBeInTheDocument();
  expect(get.mock.calls.at(-1)?.[1].params.query.offset).toBe(20);
  expect(changed).not.toHaveBeenCalled();
});
