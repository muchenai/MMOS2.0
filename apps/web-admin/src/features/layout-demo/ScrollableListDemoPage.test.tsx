import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ScrollableListDemoPage } from "./ScrollableListDemoPage";

function renderPage() {
  return render(<AppProviders><ScrollableListDemoPage /></AppProviders>);
}

it("keeps the header, filters and pager outside the table scroller", () => {
  renderPage();
  const page = screen.getByRole("region", { name: "局部滚动列表示例" });
  const table = page.querySelector(".erp-scroll-list-table");
  const pager = page.querySelector(".erp-scroll-list-pager");
  const header = screen.getByRole("columnheader", { name: "名称" });

  expect(table).not.toBeNull();
  expect(pager).not.toBeNull();
  expect(table).toContainElement(header);
  expect(table?.querySelector(".ant-table-content, .ant-table-body")).toContainElement(header);
  expect(pager).not.toContainElement(header);
  expect(within(pager as HTMLElement).getByRole("listitem", { name: "2" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "进行中" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "新 建" })).toBeInTheDocument();
  expect(screen.getByPlaceholderText("名称或负责人")).toBeInTheDocument();
  expect(table?.querySelector(".ant-table-content, .ant-table-body")).not.toContainElement(pager as HTMLElement);
});

it("filters the local rows without leaving the fixed frame", () => {
  renderPage();
  fireEvent.click(screen.getByRole("tab", { name: "已关闭" }));
  expect(screen.getByText("示例事项 1")).toBeInTheDocument();
  expect(screen.queryByText("示例事项 2")).not.toBeInTheDocument();

  fireEvent.change(screen.getByPlaceholderText("名称或负责人"), { target: { value: "周衡" } });
  fireEvent.click(screen.getByRole("button", { name: "搜索事项" }));
  expect(screen.getByText("示例事项 4")).toBeInTheDocument();
  expect(screen.queryByText("示例事项 1")).not.toBeInTheDocument();
});
