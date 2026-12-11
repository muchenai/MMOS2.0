import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { EMPTY_CAPABILITIES } from "../permissions";
import { ApiError } from "../api";
import { ProjectPersonnel } from "./ProjectPersonnel";

const { personnel, person, recruitment, getAccess, projectCandidates } = vi.hoisted(() => ({
  personnel: vi.fn(),
  person: vi.fn(),
  recruitment: vi.fn(),
  getAccess: vi.fn(),
  projectCandidates: vi.fn(),
}));
vi.mock("../../hr/api", () => ({ hrApi: { person, localOnboardingAccounts: recruitment } }));
vi.mock("../../hr/projectTrainingApi", async importOriginal => ({
  ...await importOriginal<typeof import("../../hr/projectTrainingApi")>(),
  projectTrainingApi: {
    ...(await importOriginal<typeof import("../../hr/projectTrainingApi")>()).projectTrainingApi,
    projectCandidates,
    policy: vi.fn().mockRejectedValue(new ApiError(403, "forbidden")),
  },
}));
vi.mock("../api", async importOriginal => ({
  ...await importOriginal<typeof import("../api")>(),
  api: { projectPersonnel: personnel, capabilities: getAccess },
}));

const rows = [
    { key: "person:1", employee_no: "E001", name: "参与人员", position: "质检组长", member_type: "INTERNAL", external_subject_id: null, identity_status: null, roles: ["QA"], current_member: true, sources: ["职责配置", "产出同步"], work_types: ["试标", "质检"], first_work_date: "2026-10-01", last_work_date: "2026-10-12" },
    { key: "person:2", employee_no: "E002", name: "历史参与人员", position: "", member_type: "INTERNAL", external_subject_id: null, identity_status: null, roles: [], current_member: false, sources: ["产出同步"], work_types: ["标注"], first_work_date: "2026-10-02", last_work_date: "2026-10-09" },
];
beforeEach(() => {
  personnel.mockReset().mockResolvedValue(rows);
  getAccess.mockReset().mockResolvedValue(EMPTY_CAPABILITIES);
  projectCandidates.mockReset().mockRejectedValue(new ApiError(403, "无权查看项目候选人"));
  person.mockReset();
  recruitment.mockReset();
});

it.each(["INTERNAL", "EXTERNAL"])("opens a project-only profile for a current %s member", async memberType => {
  personnel.mockResolvedValue([{ ...rows[0], member_type: memberType, special_plan: "晨星计划第三期" }]);
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  const current = within(await screen.findByRole("group", { name: "在项人员" }));
  fireEvent.click(current.getByRole("button", { name: "参与人员" }));
  const profile = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(profile.getByText("晨星计划第三期")).toBeVisible());
  expect(profile.getByText("参与人员 · 项目人员详情")).toBeVisible();
  expect(profile.getByText(memberType === "EXTERNAL" ? "外部" : "内部")).toBeVisible();
  expect(profile.queryByText(/薪资|银行卡|身份证|联系电话/)).not.toBeInTheDocument();
  expect(personnel).toHaveBeenCalledTimes(1);
  expect(person).not.toHaveBeenCalled();
});

it("preserves plan cohorts and distinguishes an explicit no-plan value from missing dossier data", async () => {
  personnel.mockResolvedValue([
    { ...rows[0], special_plan: "晨星计划第三期" },
    { ...rows[1], current_member: true, special_plan: "无" },
    { ...rows[0], key: "external:3", name: "外部成员", member_type: "EXTERNAL" },
  ]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const roster = within(await screen.findByRole("group", { name: "在项人员" }));
  const column = roster.getAllByRole("columnheader").indexOf(roster.getByRole("columnheader", { name: "特殊计划" }));
  const plans = roster.getAllByRole("row").slice(1).map(row => within(row).getAllByRole("cell")[column].textContent);
  expect(plans).toEqual(["晨星计划第三期", "无", "—"]);
});

it("separates configuration and output participation, retaining a person in both when applicable", async () => {
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "项目管理人员" }));
  const output = within(screen.getByRole("group", { name: "在项人员" }));
  expect(configured.getByText("参与人员")).toBeVisible();
  expect(configured.queryByText("历史参与人员")).not.toBeInTheDocument();
  expect(configured.getByText("职责配置")).toBeVisible();
  expect(configured.queryByText("产出同步")).not.toBeInTheDocument();
  expect(output.getByText("参与人员")).toBeVisible();
  expect(screen.queryByRole("dialog", { name: "历史参与人员" })).not.toBeInTheDocument();
  fireEvent.click(output.getByRole("button", { name: /查看历史参与人员/ }));
  const history = within(await screen.findByRole("dialog"));
  expect(history.getByText("历史参与人员（1）")).toBeInTheDocument();
  expect(history.getByText("历史参与人员")).toBeInTheDocument();
  expect(output.getByText("2026-10-01")).toBeVisible();
  expect(output.getByText("2026-10-12")).toBeVisible();
  expect(output.getByText("试标、质检")).toBeVisible();
  expect(screen.queryByText("标注员")).not.toBeInTheDocument();
});

it("places the current roster above configuration and opens history on demand", async () => {
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = await screen.findByRole("group", { name: "项目管理人员" });
  const current = screen.getByRole("group", { name: "在项人员" });
  expect(configured).toHaveClass("project-personnel-config");
  expect(current).toHaveClass("project-personnel-current");
  expect(current.nextElementSibling).toBe(configured);
  expect(screen.getByRole("button", { name: /查看历史参与人员/ })).toHaveTextContent("1");
  expect(screen.queryByRole("group", { name: "历史参与人员" })).not.toBeInTheDocument();
});

it("paginates each section independently with ten people per page", async () => {
  personnel.mockResolvedValue([
    ...Array.from({ length: 12 }, (_, index) => ({ ...rows[0], key: `c${index}`, name: `配置成员${index}`, current_member: false, sources: ["职责配置"] })),
    ...Array.from({ length: 12 }, (_, index) => ({ ...rows[1], key: `o${index}`, name: `同步成员${index}`, current_member: true })),
  ]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "项目管理人员" }));
  const output = within(screen.getByRole("group", { name: "在项人员" }));
  expect(configured.getByText("配置成员0")).toBeVisible();
  expect(configured.queryByText("配置成员10")).not.toBeInTheDocument();
  expect(output.getByText("同步成员0")).toBeVisible();
  expect(output.queryByText("同步成员10")).not.toBeInTheDocument();
  fireEvent.click(output.getByTitle("2"));
  expect(output.getByText("同步成员10")).toBeVisible();
  expect(configured.getByText("配置成员0")).toBeVisible();
  fireEvent.click(configured.getByTitle("2"));
  expect(configured.getByText("配置成员10")).toBeVisible();
  expect(output.getByText("同步成员10")).toBeVisible();
});

it("shows separate empty states", async () => {
  personnel.mockResolvedValue([]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  expect(await screen.findByText("暂无项目管理人员")).toBeVisible();
  expect(screen.getByText("暂无在项人员")).toBeVisible();
});

it("shows external identifiers without inventing company positions and filters output without losing configured people", async () => {
  personnel.mockResolvedValue([...rows, { ...rows[1], key: "external:3", employee_no: "EXT0003", name: "外部张三", member_type: "EXTERNAL", external_subject_id: 3, current_member: true, identity_status: "UNVERIFIED" }]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "项目管理人员" }));
  const output = within(screen.getByRole("group", { name: "在项人员" }));
  expect(output.getByRole("columnheader", { name: "姓名 / 人员编号" })).toBeVisible();
  expect(output.getByText("EXT0003")).toBeVisible();
  expect(output.getByText("未核实")).toBeVisible();
  const externalRow = output.getByText("外部张三").closest("tr")!;
  expect(within(externalRow).getAllByText("—").length).toBeGreaterThan(0);
  fireEvent.change(output.getByRole("textbox", { name: "搜索项目成员" }), { target: { value: "EXT0003" } });
  expect(output.getByText("外部张三")).toBeVisible();
  expect(output.queryByText("历史参与人员")).not.toBeInTheDocument();
  expect(configured.getByText("参与人员")).toBeVisible();
});

it("shows pending relation review separately from historical participation", async () => {
  personnel.mockResolvedValue([
    { ...rows[0], relation_review_state: "PENDING_REVIEW" },
    { ...rows[1], relation_review_state: "HISTORICAL" },
  ]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const output = within(await screen.findByRole("group", { name: "在项人员" }));
  expect(output.getByText("待核对")).toBeVisible();
  fireEvent.click(output.getByRole("button", { name: /查看历史参与人员/ }));
  const history = within(await screen.findByRole("dialog"));
  expect(history.getByText("历史关系")).toBeInTheDocument();
});

it("filters external participation independently of configured internal staff", async () => {
  personnel.mockResolvedValue([...rows, { ...rows[1], key: "external:3", employee_no: "EXT0003", name: "外部张三", member_type: "EXTERNAL", external_subject_id: 3, current_member: true, identity_status: "UNVERIFIED" }]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "项目管理人员" }));
  const output = within(screen.getByRole("group", { name: "在项人员" }));
  fireEvent.mouseDown(output.getByRole("combobox", { name: "人员性质" }));
  fireEvent.click(await screen.findByText("外部人员", { selector: ".ant-select-item-option-content" }));
  expect(output.getByText("EXT0003")).toBeVisible();
  expect(output.queryByText("E001")).not.toBeInTheDocument();
  expect(configured.getByText("E001")).toBeVisible();
});

it("opens the three HR sections for the selected master person and loads recruitment on selection", async () => {
  const capabilities = { ...EMPTY_CAPABILITIES, operations: {
    "hr.view_people": true, "hr.view_onboarding_cases": true, "hr.view_person_material_attachments": true,
  } };
  getAccess.mockResolvedValue(capabilities);
  person.mockResolvedValue({ current_department: { name: "交付部" }, person_id: 1, hire_date: "2024-03-18", job_level: "P5",
    dossier: { state: "AVAILABLE", intake_id: 11, values: { gender: "女", school: "测试大学" },
      attachment_fields: ["education_file", "bank_file", "identity_file"] } });
  recruitment.mockResolvedValue([{ id: 4, recruitment_number: "R-004", role: "样本复核",
    account: { status: "activated" }, contract_status: "signed" }]);
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  const current = within(await screen.findByRole("group", { name: "在项人员" }));
  fireEvent.click(current.getByRole("button", { name: "参与人员" }));
  const dialog = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(dialog.getByText("2024-03-18")).toBeVisible());
  expect(dialog.getByText("交付部")).toBeVisible();
  expect(getAccess).toHaveBeenCalledTimes(1);
  expect(dialog.getAllByRole("tab").map(tab => tab.textContent)).toEqual(["基本资料", "人员档案", "招聘来源"]);
  expect(person).toHaveBeenCalledWith(1, expect.any(AbortSignal));
  fireEvent.click(dialog.getByRole("tab", { name: "人员档案" }));
  expect(dialog.getByText("测试大学")).toBeVisible();
  expect(dialog.getByRole("link", { name: "查看学历证明附件" })).toBeVisible();
  expect(dialog.queryByText(/银行卡附件|查看证件附件/)).not.toBeInTheDocument();
  expect(recruitment).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole("tab", { name: "招聘来源" }));
  expect(await dialog.findByText("R-004")).toBeVisible();
  expect(recruitment).toHaveBeenCalledWith(expect.any(AbortSignal), 1);
  fireEvent.click(dialog.getByRole("button", { expanded: false }));
  expect(dialog.getByText("样本复核")).toBeVisible();
});

it.each(["external:1", "candidate:1"])("never treats %s as an employee with the same numeric ID", async key => {
  personnel.mockResolvedValue([{ ...rows[0], key }]);
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  fireEvent.click(within(await screen.findByRole("group", { name: "在项人员" })).getByRole("button", { name: "参与人员" }));
  await waitFor(() => expect(screen.getByText(/尚未关联人员主库档案/)).toBeVisible());
  expect(person).not.toHaveBeenCalled();
  expect(recruitment).not.toHaveBeenCalled();
});

it("shows read-only monthly cost label without HR permissions and renders labels and values inline", async () => {
  personnel.mockResolvedValue([
    { ...rows[0], monthly_cost_label: { month: "2026-12-01", label: "L3", pending: false } },
    { ...rows[1], key: "person:3", name: "待补成员", current_member: true, monthly_cost_label: { month: "2026-12-01", label: "", pending: true } },
  ]);
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  const current = within(await screen.findByRole("group", { name: "在项人员" }));
  fireEvent.click(current.getByRole("button", { name: "参与人员" }));
  const dialog = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(dialog.getByText("L3")).toBeVisible());
  expect(person).not.toHaveBeenCalled();
  expect(dialog.queryByRole("button", { name: /补填|纠错/ })).not.toBeInTheDocument();
  const costLabel = dialog.getByText("人员成本级别", { selector: ".ant-descriptions-item-label" });
  expect(costLabel.closest(".ant-descriptions-item-container")).toHaveTextContent("人员成本级别L3");

  fireEvent.click(dialog.getByRole("button", { name: "Close" }));
  fireEvent.click(current.getByRole("button", { name: "待补成员" }));
  const pendingDialog = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(pendingDialog.getByText("待补标签")).toBeVisible());
  expect(pendingDialog.queryByRole("button", { name: /补填|纠错/ })).not.toBeInTheDocument();
});

it("shows read-only monthly cost label and horizontal single-line fields in authorized HR profile", async () => {
  const capabilities = { ...EMPTY_CAPABILITIES, operations: { "hr.view_people": true, "hr.maintain_monthly_cost_label": true } };
  getAccess.mockResolvedValue(capabilities);
  personnel.mockResolvedValue([
    { ...rows[0], monthly_cost_label: { month: "2026-12-01", label: "QA", pending: false } },
  ]);
  person.mockResolvedValue({
    current_department: { name: "交付部" },
    person_id: 1,
    hire_date: "2024-03-18",
    job_level: "P5",
    can_edit_monthly_cost_label: true,
    monthly_cost_label_options: ["QA", "L3"],
    monthly_cost_label: { month: "2026-12-01", label: "QA", delivery_line: "通用评测交付线", version: 2, pending: false, source: "MANUAL" },
    dossier: { state: "AVAILABLE", intake_id: 11, values: { gender: "女" }, attachment_fields: [] },
  });
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  const current = within(await screen.findByRole("group", { name: "在项人员" }));
  fireEvent.click(current.getByRole("button", { name: "参与人员" }));
  const dialogEl = await screen.findByRole("dialog");
  const dialog = within(dialogEl);
  await waitFor(() => expect(dialog.getByText("2024-03-18")).toBeVisible());

  const basicPanel = dialogEl.querySelector(".person-detail__basic");
  expect(basicPanel).not.toBeNull();
  const basicScope = within(basicPanel as HTMLElement);
  const costLabel = basicScope.getByText("人员成本级别", { selector: ".ant-descriptions-item-label" });
  expect(costLabel.closest(".ant-descriptions-item-container")).toHaveTextContent("人员成本级别QA");
  const genderLabel = basicScope.getByText("性别", { selector: ".ant-descriptions-item-label" });
  expect(genderLabel.closest(".ant-descriptions-item-container")).toHaveTextContent("性别女");
  expect(basicScope.queryByRole("button", { name: /补填|纠错/ })).not.toBeInTheDocument();

  const summaryPanel = dialogEl.querySelector(".project-person-profile__summary");
  expect(summaryPanel).not.toBeNull();
  const summaryScope = within(summaryPanel as HTMLElement);
  const summaryCostLabel = summaryScope.getByText("人员成本级别", { selector: ".ant-descriptions-item-label" });
  expect(summaryCostLabel.closest(".ant-descriptions-item-container")).toHaveTextContent("人员成本级别QA");
});
