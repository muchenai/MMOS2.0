import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { DetailPageHeader, ObjectDetailPage, CommercialDetail, ReviewWorkspace } from "@mmos/ui";
import { AppProviders } from "../app/AppProviders";

it("keeps back navigation beside the title and separate from business actions", () => {
  const back = vi.fn();
  render(<AppProviders><DetailPageHeader title="客户甲" status={<span>启用</span>} back={{label:"返回客户台账",onClick:back}} actions={<button>编辑</button>} /></AppProviders>);
  const heading = screen.getByRole("heading", {name:"客户甲"});
  const header = heading.closest("header")!;
  expect(within(header).getByRole("button",{name:"返回客户台账"}).textContent).toBe("");
  expect(within(header).getByText("启用")).toBeVisible();
  expect(heading).toHaveAttribute("tabindex","-1");
  fireEvent.click(within(header).getByRole("button",{name:"返回客户台账"}));
  expect(back).toHaveBeenCalledOnce();
  expect(screen.getByRole("button",{name:"编辑"})).toBeVisible();
});

it("shares detail navigation in object and commercial templates", () => {
  const back = vi.fn();
  const view = render(<AppProviders><ObjectDetailPage title="发票详情" back={{label:"返回项目财务",onClick:back}}>内容</ObjectDetailPage></AppProviders>);
  fireEvent.click(screen.getByRole("button",{name:"返回项目财务"}));
  view.rerender(<AppProviders><CommercialDetail title="验收详情" onBack={back}>内容</CommercialDetail></AppProviders>);
  fireEvent.click(screen.getByRole("button",{name:"返回列表"}));
  expect(back).toHaveBeenCalledTimes(2);
});

it("keeps review status once beside the title with a defined back destination", () => {
  const back = vi.fn();
  render(<AppProviders><ReviewWorkspace title="审批详情" description="" back={{label:"返回待办中心",onClick:back}} status={<span>待审批</span>} metadata={[]} decision={null} history={null}>内容</ReviewWorkspace></AppProviders>);
  expect(screen.getAllByText("待审批")).toHaveLength(1);
  expect(screen.getByText("待审批").closest("header")).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"返回待办中心"}));
  expect(back).toHaveBeenCalledOnce();
});
