import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { hrApi, type LocalOnboardingRow, type LocalTrainingRow } from "./api";
import { LocalOnboardingPage } from "./LocalOnboardingPage";

vi.mock("./api", () => ({ hrApi: { localOnboardingAccounts: vi.fn(), simulateLocalContractLaunch: vi.fn(),
  localTrainingCandidates: vi.fn(), simulateLocalOnboardingAccount: vi.fn(), localRegistrationOptions: vi.fn() } }));

it("combines a specific missing item with search and signing status without treating unverified records as complete", async () => {
  const base: LocalOnboardingRow = {
    id: 1, recruitment_number: "DEMO-101", person_name: null, employee_no: null,
    project: "测试项目", training_passed_date: null, hiring_confirmed: false,
    registration_completed: false, account: { status: "pending" }, contract_status: "signed",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: ["personal_data", "account_activation"],
    recruitment_link_verified: true, training_account_followup_required: false, can_simulate: false,
  };
  vi.mocked(hrApi.localOnboardingAccounts).mockResolvedValue([
    base,
    { ...base, id: 2, recruitment_number: "DEMO-102", contract_status: "unsigned" },
    { ...base, id: 3, recruitment_number: "DEMO-103", recruitment_link_verified: false },
    { ...base, id: 4, recruitment_number: "OTHER-104", registration_blockers: ["account_activation"] },
  ]);
  render(<LocalOnboardingPage />);
  const table = within(screen.getByRole("region", { name: "入职清单表格区" }));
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

it("keeps the dialog and list visible while reloading after a contract launch", async () => {
  const row: LocalOnboardingRow = {
    id: 7, recruitment_number: "DEMO-107", person_name: null, employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: false,
    registration_completed: false, account: { status: "activated" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: false, training_account_followup_required: false, can_simulate: true,
  };
  let resolveRefresh!: (rows: LocalOnboardingRow[]) => void;
  const refresh = new Promise<LocalOnboardingRow[]>(resolve => { resolveRefresh = resolve; });
  const load = vi.mocked(hrApi.localOnboardingAccounts).mockReset()
    .mockResolvedValueOnce([row]).mockReturnValueOnce(refresh);
  const launch = { status: "launched", task_id: "demo-contract-7", missing: [] } as const;
  vi.mocked(hrApi.simulateLocalContractLaunch).mockResolvedValue({ ...launch, missing: [] });
  render(<LocalOnboardingPage />);
  fireEvent.click(await screen.findByRole("button", { name: "办理入职清单 7" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByRole("link", { name: "去候选人库" })).toHaveAttribute(
    "href", "/hr/candidates?recruitment_number=DEMO-107&onboarding_id=7",
  );
  const account = within(dialog).getByText("展开详情").closest("details");
  account?.setAttribute("open", "");
  fireEvent.click(within(dialog).getByRole("button", { name: "模拟发起签约" }));

  await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
  expect(screen.getByRole("dialog")).toBe(dialog);
  expect(within(dialog).getByText("可以发起")).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "DEMO-107" })).toBeInTheDocument();
  expect(dialog).toContainElement(account);
  expect(account).toHaveAttribute("open");
  await act(async () => resolveRefresh([{ ...row, contract_launch: { ...launch, missing: [] } }]));
  expect(within(dialog).getByText("demo-contract-7")).toBeInTheDocument();
  expect(within(dialog).getByText("等待签署结果。")).toBeInTheDocument();
});


it("shows both recruitment numbers before confirming the onboarding link", async () => {
  const row: LocalOnboardingRow = {
    id: 7, recruitment_number: "DEMO-107", person_name: null, employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: true,
    registration_completed: false, account: { status: "activated" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: false, training_account_followup_required: false, can_simulate: true,
  };
  const candidate: LocalTrainingRow = {
    id: 8, source_record_id: "test-candidate", recruitment_number: "DEMO-107", number_verified: true,
    day_one_passed: true, day_one_outcome: "passed", day_two_outcome: null,
    onboarding_id: null, reserve_requirement: null, subsidy_amount: null, subsidy_days: null,
    can_edit: true, can_correct: false, can_create_onboarding: true,
  };
  vi.mocked(hrApi.localOnboardingAccounts).mockReset().mockResolvedValue([row]);
  vi.mocked(hrApi.localTrainingCandidates).mockResolvedValue([candidate]);
  const confirm = vi.mocked(hrApi.simulateLocalOnboardingAccount).mockResolvedValue(row.account);
  render(<LocalOnboardingPage initialId={7} />);
  fireEvent.click(await screen.findByRole("button", { name: "核对招聘编号关联" }));
  const review = within(screen.getByRole("region", { name: "招聘编号核对" }));
  expect(await review.findByText("候选人库已核验该编号。请确认是同一位候选人。")).toBeInTheDocument();
  expect(review.getAllByText("DEMO-107")).toHaveLength(2);
  expect(confirm).not.toHaveBeenCalled();
  fireEvent.click(review.getByRole("button", { name: "确认关联" }));
  await waitFor(() => expect(confirm).toHaveBeenCalledWith(7, "verify_materials"));
});


it("searches registration options and loads positions and managers for the selected department", async () => {
  const row: LocalOnboardingRow = {
    id: 7, recruitment_number: "DEMO-107", person_name: null, employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: true,
    registration_completed: false, account: { status: "activated" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: true, training_account_followup_required: false, can_simulate: true,
  };
  vi.mocked(hrApi.localOnboardingAccounts).mockReset().mockResolvedValue([row]);
  const list = vi.mocked(hrApi.localRegistrationOptions).mockImplementation(async (_, kind) =>
    kind === "departments" ? [{ id: 12, label: "交付部 · 沐晨" }] : []);
  render(<LocalOnboardingPage initialId={7} />);
  fireEvent.click(await screen.findByRole("button", { name: "补充入职资料" }));

  const department = screen.getByRole("combobox", { name: "部门" });
  fireEvent.mouseDown(department);
  await waitFor(() => {
    expect(document.querySelector('.ant-select-item-option[title="交付部 · 沐晨"]')).not.toBeNull();
  });
  fireEvent.click(document.querySelector('.ant-select-item-option[title="交付部 · 沐晨"]')!);
  await waitFor(() => {
    expect(list).toHaveBeenCalledWith(7, "positions", 12, "", expect.any(AbortSignal));
    expect(list).toHaveBeenCalledWith(7, "managers", 12, "", expect.any(AbortSignal));
  });
});
