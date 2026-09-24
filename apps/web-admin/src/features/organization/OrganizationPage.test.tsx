import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { OrganizationPage } from "./OrganizationPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("shows departments and company positions", async () => {
  get.mockImplementation(async (path: string) => ({
    data: path.endsWith("departments")
      ? [
          {
            id: 1,
            organization_code: "C1",
            organization_name: "总公司",
            organization_type: "COMPANY",
            parent_id: null,
            status: "ACTIVE",
          },
          {
            id: 2,
            organization_code: "HR",
            organization_name: "人事处",
            organization_type: "DEPARTMENT",
            parent_id: 1,
            status: "ACTIVE",
          },
        ]
      : [
          {
            id: 3,
            position_code: "P-HR",
            position_name: "招聘专员",
            company_id: 1,
            status: "ACTIVE",
          },
        ],
    response: new Response(),
  }));

  render(
    <AppProviders>
      <OrganizationPage />
    </AppProviders>,
  );

  expect((await screen.findAllByText("人事处")).length).toBeGreaterThan(0);
  fireEvent.click(screen.getByRole("tab", { name: "职位" }));
  expect(await screen.findByText("招聘专员")).toBeInTheDocument();
});

it("shows a minimal current assignment summary", async () => {
  get.mockImplementation(async (path: string) => ({
    data: path.endsWith("assignments")
      ? { total: 1, items: [{ person_id: 4, employee_no: "E-1", name: "张三", department_id: 2, department_name: "人事处", position_name: "招聘专员" }] }
      : [],
    response: new Response(),
  }));
  render(<AppProviders><OrganizationPage /></AppProviders>);

  fireEvent.click(await screen.findByRole("tab", { name: "员工任职" }));
  expect(await screen.findByText("E-1")).toBeInTheDocument();
  expect(screen.getByText("张三")).toBeInTheDocument();
});
