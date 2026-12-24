import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { ProjectPersonnel } from "./ProjectPersonnel";

const { personnel, profileApi, projectCandidates } = vi.hoisted(() => ({
  personnel: vi.fn(),
  profileApi: vi.fn(),
  projectCandidates: vi.fn(),
}));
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
  api: { projectPersonnel: personnel, projectPersonnelProfile: profileApi },
}));

const rows = [
  { key: "person:1", person_id: 1, employee_no: "E001", name: "参与人员", position: "质检组长", member_type: "INTERNAL", external_subject_id: null, identity_status: null, roles: ["QA"], current_member: true, sources: ["职责配置", "产出同步"], work_types: ["试标", "质检"], first_work_date: "2026-10-01", last_work_date: "2026-10-12" },
  { key: "person:2", person_id: 2, employee_no: "E002", name: "历史参与人员", position: "", member_type: "INTERNAL", external_subject_id: null, identity_status: null, roles: [], current_member: false, sources: ["产出同步"], work_types: ["标注"], first_work_date: "2026-10-02", last_work_date: "2026-10-09" },
];

const masterProfile = {
  key: "person:1",
  person_id: 1,
  employee_no: "E001",
  name: "参与人员",
  position: "质检组长",
  member_type: "INTERNAL",
  identity_status: null,
  current_member: true,
  roles: ["QA"],
  sources: ["职责配置", "产出同步"],
  work_types: ["试标", "质检"],
  first_work_date: "2026-10-01",
  last_work_date: "2026-10-12",
  relation_review_state: "NORMAL" as const,
  training_stage: null,
  onboarding_anomalies: [],
  special_plans: ["晨星计划第三期"],
  monthly_cost_label: { month: "2026-12-01", label: "L3", pending: false },
  has_master_profile: true,
  employment_status: "EMPLOYED" as const,
  department_name: "交付部",
  position_name: "质检组长",
  work_location_name: "重庆",
  manager_name: "李经理",
  gender: "女",
  work_email: "member@muchen.test",
  company_feishu_account: "fs-e001",
  company_feishu_account_conflict: false,
  employment_type: "FULL_TIME",
  personnel_stage: "REGULAR" as const,
  job_level: "P5",
  hire_date: "2024-03-18",
  on_duty_days: 365,
  onboarding_contract_status: "SIGNED" as const,
  background: {
    education: "本科",
    institution_tier: "985",
    school: "测试大学",
    major: "软件工程",
    major_type: "理工",
    graduation: "2024年6月",
    english: "CET6",
    ability_tags: "双语评测、代码质检",
    work_experience_summary: "3年多模态评测经验",
    resume_supplement: "擅长代码与推理题质检",
    education_attachments: [
      {
        name: "学历证明附件.pdf",
        download_url: "/api/v1/annotation-projects/projects/1/personnel/person:1/education-attachments/intake_education_file",
        state: null,
        observed_at: "2026-10-01T08:00:00Z",
        current_source_available: true,
      },
      {
        name: "学信网认证报告.pdf",
        download_url: "/api/v1/annotation-projects/projects/1/personnel/person:1/education-attachments/archive_" + "a".repeat(64),
        state: "ARCHIVED" as const,
        observed_at: "2026-10-02T08:00:00Z",
        current_source_available: true,
      },
    ],
  },
};

beforeEach(() => {
  personnel.mockReset().mockResolvedValue(rows);
  profileApi.mockReset().mockResolvedValue(masterProfile);
  projectCandidates.mockReset().mockRejectedValue(new ApiError(403, "无权查看项目候选人"));
});

it("shows two project-staffing tabs without HR privacy fields, attachments, or recruitment tab", async () => {
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  const current = within(await screen.findByRole("group", { name: "在项人员" }));
  fireEvent.click(current.getByRole("button", { name: "参与人员" }));
  const dialogEl = await screen.findByRole("dialog");
  const dialog = within(dialogEl);

  await waitFor(() => expect(dialog.getByText("交付部")).toBeVisible());
  expect(profileApi).toHaveBeenCalledWith(1, "person:1", expect.any(AbortSignal));
  expect(dialog.getByText("参与人员 · 项目人员详情")).toBeVisible();
  expect(dialog.getAllByRole("tab").map(tab => tab.textContent)).toEqual(["用人概览", "能力与背景"]);
  expect(dialog.queryByRole("tab", { name: /基本资料|人员档案|招聘来源/ })).not.toBeInTheDocument();

  // 顶部组织条包含 4 项，不含任职字段状态与法人公司
  expect(dialog.getByText("重庆")).toBeVisible();
  expect(dialog.getByText("李经理")).toBeVisible();
  expect(dialog.queryByText(/任职字段状态|档案状态|建档时间|首次参加工作日期|试用期开始日期|转正日期/)).not.toBeInTheDocument();

  // 页签 1：用人概览（项目参与信息默认展开 + 岗位与用工信息含性别、工作邮箱、企业飞书账号、只读成本级别）
  expect(dialog.getByText("本项目参与情况")).toBeVisible();
  expect(dialog.getByText("试标、质检")).toBeVisible();
  expect(dialog.getByText("2024-03-18")).toBeVisible();
  expect(dialog.getByText("365 天")).toBeVisible();
  expect(dialog.getByText("fs-e001")).toBeVisible();
  expect(dialog.getByText("member@muchen.test")).toBeVisible();
  expect(dialog.getByText("晨星计划第三期")).toBeVisible();
  expect(dialog.queryByRole("button", { name: /补填|纠错/ })).not.toBeInTheDocument();

  const basicPanel = dialogEl.querySelector(".person-detail__basic");
  expect(basicPanel).not.toBeNull();
  const basicScope = within(basicPanel as HTMLElement);
  const costLabel = basicScope.getByText("人员成本级别", { selector: ".ant-descriptions-item-label" });
  expect(costLabel.closest(".ant-descriptions-item-container")).toHaveTextContent("人员成本级别L3");
  const genderLabel = basicScope.getByText("性别", { selector: ".ant-descriptions-item-label" });
  expect(genderLabel.closest(".ant-descriptions-item-container")).toHaveTextContent("性别女");

  // 确认不包含隐私字段
  expect(dialog.queryByText(/联系电话|联系地址|紧急联系人|个人飞书|身份证|民族|政治面貌|生日|籍贯|曾用名|银行卡|薪资/)).not.toBeInTheDocument();

  // 页签 2：能力与背景（展示可下载的学历证明附件，不含其他敏感附件与 HR 核验标签）
  fireEvent.click(dialog.getByRole("tab", { name: "能力与背景" }));
  expect(dialog.getByText("测试大学")).toBeVisible();
  expect(dialog.getByText("985")).toBeVisible();
  expect(dialog.getByText("软件工程")).toBeVisible();
  expect(dialog.getByText("CET6")).toBeVisible();
  expect(dialog.getByText("双语评测、代码质检")).toBeVisible();
  expect(dialog.getByText("3年多模态评测经验")).toBeVisible();
  expect(dialog.getByText("擅长代码与推理题质检")).toBeVisible();
  expect(dialog.getByText("学历证明附件", { selector: ".ant-descriptions-item-label" })).toBeVisible();
  const intakeLink = dialog.getByRole("link", { name: /学历证明附件\.pdf/ });
  expect(intakeLink).toHaveAttribute(
    "href",
    "/api/v1/annotation-projects/projects/1/personnel/person:1/education-attachments/intake_education_file",
  );
  expect(intakeLink).toHaveAttribute("download", "学历证明附件.pdf");
  const archiveLink = dialog.getByRole("link", { name: /学信网认证报告\.pdf/ });
  expect(archiveLink).toHaveAttribute(
    "href",
    `/api/v1/annotation-projects/projects/1/personnel/person:1/education-attachments/archive_${"a".repeat(64)}`,
  );
  expect(archiveLink).toHaveAttribute("download", "学信网认证报告.pdf");
  expect(dialog.queryByText(/银行卡附件|证件附件|已提供|暂无资料|来源已核验/)).not.toBeInTheDocument();
});

it("shows read-only pending monthly cost label without edit buttons", async () => {
  personnel.mockResolvedValue([
    { ...rows[0], monthly_cost_label: { month: "2026-12-01", label: "", pending: true } },
  ]);
  profileApi.mockResolvedValue({
    ...masterProfile,
    monthly_cost_label: { month: "2026-12-01", label: "", pending: true },
  });
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  fireEvent.click(within(await screen.findByRole("group", { name: "在项人员" })).getByRole("button", { name: "参与人员" }));
  const dialog = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(dialog.getByText("待补标签")).toBeVisible());
  expect(dialog.queryByRole("button", { name: /补填|纠错/ })).not.toBeInTheDocument();
});

it("preserves plan cohorts and distinguishes an explicit no-plan value from missing dossier data", async () => {
  personnel.mockResolvedValue([
    { ...rows[0], special_plan: "晨星计划第三期" },
    { ...rows[1], current_member: true, special_plan: "无" },
    { ...rows[0], key: "external:3", person_id: null, name: "外部成员", member_type: "EXTERNAL" },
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
  personnel.mockResolvedValue([...rows, { ...rows[1], key: "external:3", person_id: null, employee_no: "EXT0003", name: "外部张三", member_type: "EXTERNAL", external_subject_id: 3, current_member: true, identity_status: "UNVERIFIED" }]);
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
  expect(configured.getByText("E001")).toBeVisible();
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
  personnel.mockResolvedValue([...rows, { ...rows[1], key: "external:3", person_id: null, employee_no: "EXT0003", name: "外部张三", member_type: "EXTERNAL", external_subject_id: 3, current_member: true, identity_status: "UNVERIFIED" }]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "项目管理人员" }));
  const output = within(screen.getByRole("group", { name: "在项人员" }));
  fireEvent.mouseDown(output.getByRole("combobox", { name: "人员性质" }));
  fireEvent.click(await screen.findByText("外部人员", { selector: ".ant-select-item-option-content" }));
  expect(output.getByText("EXT0003")).toBeVisible();
  expect(output.queryByText("E001")).not.toBeInTheDocument();
  expect(configured.getByText("E001")).toBeVisible();
});

it.each(["external:1", "candidate:1"])("never treats %s as an employee with the same numeric ID", async key => {
  personnel.mockResolvedValue([{ ...rows[0], key, person_id: null, member_type: key.startsWith("external:") ? "EXTERNAL" : "INTERNAL" }]);
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  fireEvent.click(within(await screen.findByRole("group", { name: "在项人员" })).getByRole("button", { name: "参与人员" }));
  const dialog = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(dialog.getByText(/尚未关联人员主库档案/)).toBeVisible());
  expect(dialog.getByText("本项目参与情况")).toBeVisible();
  expect(dialog.queryByText(/薪资|银行卡|身份证|联系电话/)).not.toBeInTheDocument();
  expect(profileApi).not.toHaveBeenCalled();
});


it("shows the authorized month rate only for the current project and clears it after switching", async () => {
  const row = { ...rows[0], roster_employment_type: "线上实习生", monthly_cost_label: { month: "2026-12-01", label: "L2", pending: false } };
  personnel.mockResolvedValueOnce([{...row, roster_cost: { month: "2026-12-01", daily_rate: "457.73" }}])
    .mockResolvedValueOnce([{...row, roster_cost: null, roster_is_part_time: true}]);
  const { rerender } = render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const current = within(await screen.findByRole("group", {name:"在项人员"}));
  expect(current.getByText("线上实习生")).toBeVisible();
  fireEvent.focus(current.getByRole("button",{name:"L2"}));
  await waitFor(() => expect(screen.getByText(/2026-12 · 457.73 元/)).toBeVisible());
  rerender(<ProjectPersonnel projectId={2} onDenied={vi.fn()} />);
  expect(await screen.findByText("内部 · 兼职")).toBeVisible();
  expect(screen.queryByRole("button",{name:"L2"})).not.toBeInTheDocument();
  expect(screen.queryByText(/457.73/)).not.toBeInTheDocument();
});

it("keeps part-time out of employment-type in the person profile drawer", async () => {
  personnel.mockResolvedValue([{ ...rows[0], roster_employment_type: "", roster_is_part_time: true }]);
  profileApi.mockResolvedValue({ ...masterProfile, employment_type: "PART_TIME", roster_employment_type: "", roster_is_part_time: true });
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  fireEvent.click(within(await screen.findByRole("group", { name: "在项人员" })).getByRole("button", { name: "参与人员" }));
  const dialogEl = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialogEl).getByText("交付部")).toBeVisible());
  const basicScope = within(dialogEl.querySelector(".person-detail__basic") as HTMLElement);
  expect(basicScope.getByText("人员身份", { selector: ".ant-descriptions-item-label" }).closest(".ant-descriptions-item-container")).toHaveTextContent("人员身份内部 · 兼职");
  expect(basicScope.getByText("用工类型", { selector: ".ant-descriptions-item-label" }).closest(".ant-descriptions-item-container")).toHaveTextContent("用工类型—");
});

it("PRJ-05: translates raw MEMBER role enum to 项目成员 and preserves nowrap headers", async () => {
  personnel.mockResolvedValue([{ ...rows[0], roles: ["MEMBER", "试标人员"] }]);
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <ProjectPersonnel projectId={1} onDenied={vi.fn()} />
  </ConfigProvider>);
  const current = within(await screen.findByRole("group", { name: "在项人员" }));
  expect(current.getByText("项目成员、试标人员")).toBeInTheDocument();
  expect(current.queryByText(/MEMBER/)).not.toBeInTheDocument();
});
