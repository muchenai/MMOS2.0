import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { buildNavigation, findNavigationLabel } from "../../app/navigation";
import { EMPTY_CAPABILITIES } from "./permissions";
import BusinessPages from "./BusinessPages";
import { CustomerContacts } from "./CustomerContacts";

const { get, patch } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, PATCH: patch },
}));
const customers = {
  count: 2,
  items: [
    {
      customer_id: 7,
      customer_code: "KH7",
      customer_name: "客户甲",
      customer_full_name: "客户甲有限公司",
    },
    {
      customer_id: 8,
      customer_code: "KH8",
      customer_name: "客户乙",
      customer_full_name: "客户乙有限公司",
    },
  ],
};
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => ({
    response: new Response(),
    data: path.endsWith("/capabilities")
      ? {
          can_view_all: true,
          can_manage: true,
          can_view_visits: false,
          can_manage_visits: false,
          can_manage_project_customers_all: false,
        }
      : path.endsWith("/customer-company-options")
        ? { count: 1, items: [{ company_id: 18, company_code: "ZT18", customer_id: 8, customer_code: "KH8", customer_name: "客户乙", short_name: "主体乙", full_name: "主体乙有限公司", status: "ACTIVE" }] }
      : path.endsWith("/customer-contacts")
        ? {
            count: 1,
            items: [
              {
                id: 11,
                customer_id: 7,
                customer_name: "客户甲",
                name: "联系人甲",
                version: 1,
                can_edit: true,
                can_view_visits: false,
              },
            ],
          }
        : customers,
  }));
  patch.mockResolvedValue({
    response: new Response(),
    data: {
      id: 11,
      customer_id: 8,
      customer_name: "客户乙",
      name: "联系人甲",
      version: 2,
      can_edit: true,
      can_view_visits: false,
    },
  });
});

it.each([
  "annotation.view_customer_contacts",
  "annotation.manage_customer_contacts",
  "annotation.view_customer_visits",
  "annotation.manage_customer_visits",
  "annotation.manage_project_customers",
])(
  "opens the canonical read-only customer route with only %s",
  async (operation) => {
    const capabilities = {
      ...EMPTY_CAPABILITIES,
      operations: { [operation]: true },
    };
    const navigation = buildNavigation({ capabilities, canReadAudit: false });
    expect(findNavigationLabel(navigation, "/finance/customers")).toBe(
      "客户台账",
    );
    render(
      <AppProviders>
        <BusinessPages
          path="/finance/customers"
          capabilities={capabilities}
          navigate={vi.fn()}
          userId={1}
        />
      </AppProviders>,
    );
    // The read-only ledger lists business customers; full legal names now live on company subjects.
    expect(await screen.findByText("客户甲")).toBeVisible();
    expect(get.mock.calls.map(([path]) => path)).toEqual([
      "/api/v1/annotation-projects/customers/summary-fields",
    ]);
    expect(
      screen.queryByRole("button", { name: "新建客户" }),
    ).not.toBeInTheDocument();
  },
);

it("uses customer summaries to move an unreferenced contact without project permission", async () => {
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CustomerContacts customerId={7} customerName="客户甲" />
      </ConfigProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "编辑联系人" }));
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/customers/summary-fields",
      expect.objectContaining({
        params: { query: { search: "", offset: 0, limit: 20 } },
      }),
    ),
  );
  // Contacts belong to a company subject: pick the business customer first, then its subject.
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "筛选客户" }));
  fireEvent.click(await screen.findByText("KH8 · 客户乙"));
  // Changing customer remounts the subject picker for that customer; wait for its options.
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/customer-company-options", expect.objectContaining({ params: { query: expect.objectContaining({ customer_id: 8 }) } })));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "所属公司主体" }));
  fireEvent.click(await screen.findByText("主体乙 · 主体乙有限公司"));
  fireEvent.click(screen.getByRole("button", { name: "保存联系人" }));
  await waitFor(() =>
    expect(patch).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/customer-contacts/{contact_id}",
      expect.objectContaining({
        body: { company_id: 18, name: "联系人甲", version: 1 },
      }),
    ),
  );
  expect(
    get.mock.calls.some(([path]) => path.includes("/options/customers")),
  ).toBe(false);
});
