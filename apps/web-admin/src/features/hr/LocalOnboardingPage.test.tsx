import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { hrApi, type LocalOnboardingRow } from "./api";
import { LocalOnboardingPage } from "./LocalOnboardingPage";

vi.mock("./api", () => ({ hrApi: { localOnboardingAccounts: vi.fn() } }));

it("combines a specific missing item with search and signing status without treating unverified records as complete", async () => {
  const base: LocalOnboardingRow = {
    id: 1, recruitment_number: "DEMO-101", person_name: null, employee_no: null,
    project: "测试项目", training_passed_date: null, hiring_confirmed: false,
    registration_completed: false, account: { status: "pending" }, contract_status: "signed",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: ["personal_data", "account_activation"],
    recruitment_link_verified: true, can_simulate: false,
  };
  vi.mocked(hrApi.localOnboardingAccounts).mockResolvedValue([
    base,
    { ...base, id: 2, recruitment_number: "DEMO-102", contract_status: "unsigned" },
    { ...base, id: 3, recruitment_number: "DEMO-103", recruitment_link_verified: false },
    { ...base, id: 4, recruitment_number: "OTHER-104", registration_blockers: ["account_activation"] },
  ]);
  render(<LocalOnboardingPage />);
  const table = within(await screen.findByRole("table"));
  expect(await table.findByText("关联待核对")).toBeInTheDocument();
  expect(table.getByText("齐全")).toBeInTheDocument();

  function select(filter: string, label: string) {
    fireEvent.mouseDown(screen.getByRole("combobox", { name: filter }));
    const option = document.querySelector<HTMLElement>(`.ant-select-dropdown .ant-select-item-option[title="${label}"]`);
    expect(option).not.toBeNull();
    fireEvent.click(option!);
  }

  fireEvent.change(screen.getByRole("textbox", { name: "搜索姓名或编号" }), { target: { value: "demo" } });
  select("资料完整情况", "入职资料待核验");
  select("合同签署情况", "已签署");
  expect(table.getByText("DEMO-101")).toBeInTheDocument();
  expect(table.queryByText("DEMO-102")).not.toBeInTheDocument();
  expect(table.queryByText("DEMO-103")).not.toBeInTheDocument();
  expect(table.queryByText("OTHER-104")).not.toBeInTheDocument();
  expect(screen.getByText("共 1 条")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  expect(screen.getByText("共 4 条")).toBeInTheDocument();
});
