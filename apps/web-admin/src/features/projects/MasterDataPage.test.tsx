import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MasterDataPage } from "./MasterDataPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("keeps generated customer identifiers out of the create form", async () => {
  get.mockResolvedValue({
    data: { count: 0, items: [] },
    response: new Response(),
  });
  render(
    <AppProviders>
      <MasterDataPage kind="customers" />
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "新建客户" }));
  expect(screen.getByLabelText("客户编码")).toBeDisabled();
  expect(screen.getByLabelText("项目编号前缀")).toBeDisabled();
  expect(screen.getAllByDisplayValue("保存后自动生成")).toHaveLength(2);
  expect(screen.getByLabelText("客户名称")).toBeEnabled();
});

it.each([
  ["people", "人员", 403],
  ["people", "人员", 404],
  ["customers", "客户", 403],
  ["customers", "客户", 404],
] as const)(
  "clears the %s editor after a searched list returns %s %s",
  async (kind, title, status) => {
    let denied = false;
    get.mockImplementation(async () =>
      denied
        ? {
            error: { detail: "不可访问" },
            response: new Response(null, { status }),
          }
        : {
            data: {
              count: 1,
              items: [
                kind === "people"
                  ? {
                      person_id: 1,
                      employee_no: "PRIVATE001",
                      name: "敏感人员姓名",
                      status: "ACTIVE",
                      person_type: "INTERNAL",
                    }
                  : {
                      customer_id: 1,
                      customer_code: "PRIVATE001",
                      customer_name: "敏感客户名称",
                      project_prefix: "PRIVATE",
                      status: "ACTIVE",
                    },
              ],
            },
            response: new Response(),
          },
    );
    render(
      <AppProviders>
        <MasterDataPage kind={kind} />
      </AppProviders>,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: `编辑${title}` }),
    );
    expect(screen.getByDisplayValue("PRIVATE001")).toBeInTheDocument();
    denied = true;
    const search = screen.getByLabelText(`搜索${title}`);
    fireEvent.change(search, { target: { value: "其他记录" } });
    fireEvent.keyDown(search, { key: "Enter", code: "Enter", charCode: 13 });
    expect(await screen.findByText(/已清除页面资料/)).toBeInTheDocument();
    expect(screen.queryByDisplayValue("PRIVATE001")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: `保存${title}` }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(kind === "people" ? "敏感人员姓名" : "敏感客户名称"),
    ).not.toBeInTheDocument();

    // A subsequent successful read must not resurrect the discarded editor copy.
    denied = false;
    fireEvent.click(screen.getByRole("button", { name: /^刷\s*新$/ }));
    expect(
      await screen.findByRole("button", { name: `编辑${title}` }),
    ).toBeInTheDocument();
    expect(screen.queryByDisplayValue("PRIVATE001")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: `保存${title}` }),
    ).not.toBeInTheDocument();
  },
);
