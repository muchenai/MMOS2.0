import { legacyCapabilities, requirementFixture } from "../../test/fixtures";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { RequirementDetail, RequirementsList } from "./RequirementsPage";
import RequirementCreate from "../../pages/requirement-create";
import BusinessPages from "./BusinessPages";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, POST: post, PATCH: patch },
}));

const rows = [
  {
    id: 1,
    can_edit: true, can_submit: true, can_claim: false,
    requirement_code: "REQ-001",
    name: "待补充需求",
    customer_id: 1,
    business_type: "语音",
    confidentiality_level: "L2",
    status: "INCOMPLETE",
    version: 1,
  },
  {
    id: 2,
    can_edit: false, can_submit: false, can_claim: true,
    requirement_code: "REQ-002",
    name: "可承接需求",
    customer_id: 2,
    business_type: "文本",
    confidentiality_level: "L2",
    status: "AVAILABLE",
    version: 1,
  },
  {
    id: 3,
    can_edit: false, can_submit: false, can_claim: false,
    requirement_code: "REQ-003",
    name: "已承接需求",
    customer_id: 3,
    business_type: "文本",
    confidentiality_level: "L2",
    status: "CLAIMED",
    version: 2,
  },
];

beforeEach(() => {
  window.history.replaceState({}, "", "/requirements");
  vi.resetAllMocks();
  get.mockResolvedValue({
    data: { count: rows.length, items: rows },
    response: new Response(),
  });
});

it.each(["/requirements/available", "/requirements/2"])("routes PMO initiation through the assigned-PM flow from %s", async path => {
  const navigate = vi.fn();
  const available = { ...requirementFixture, ...rows[1], can_claim: false };
  get.mockImplementation((url: string) => Promise.resolve({ data: url.endsWith("/customer-options") ? { count: 0, items: [] } : url.endsWith("/pm-options")
    ? { count: 1, items: [{ id: 42, label: "负责PM · E42" }] }
    : url.endsWith("/requirements") ? { count: 1, items: [available] } : available, response: new Response() }));
  post.mockResolvedValue({ data: { id: 91 }, response: new Response() });
  render(<BusinessPages path={path} navigate={navigate} userId={8} capabilities={{ ...legacyCapabilities,
    permissions_mode: "GRANULAR", can_pmo_ordinary_initiate: true, operations: { "annotation.view_all_requirements": true, "annotation.assign_application_pm": true },
  }} />);
  // BusinessPages loads the list lazily on the first navigation in a CI worker.
  fireEvent.click(await screen.findByRole("button", { name: "发起立项申请" }, { timeout: 5000 }));
  const dialog = await screen.findByRole("dialog", { name: "发起立项申请" });
  expect(within(dialog).getByText("可承接需求")).toBeInTheDocument();
  expect(within(dialog).queryByRole("searchbox")).not.toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "创建草稿并填写" })).toBeDisabled();
  fireEvent.mouseDown(within(dialog).getByRole("combobox", { name: "项目 PM" }));
  fireEvent.click(await screen.findByText("负责PM · E42"));
  fireEvent.click(within(dialog).getByRole("button", { name: "创建草稿并填写" }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/91"));
  expect(post).toHaveBeenCalledExactlyOnceWith("/api/v1/annotation-projects/applications/pmo", expect.objectContaining({
    body: { requirement_id: 2, version: 1, pm_id: 42, idempotency_key: expect.any(String) },
  }));
});

it.each([
  ["available", "可承接", "AVAILABLE"],
  ["applying", "承接中", "CLAIMING"],
  ["claimed", "已承接", "CLAIMED"],
  ["offline", "已下架", "OFFLINE"],
])("opens the %s requirement page with its fixed filter", async (path, title, status) => {
  render(<BusinessPages path={`/requirements/${path}`} navigate={vi.fn()} userId={1}
    capabilities={{ ...legacyCapabilities, manage_all_projects: true, can_view_projects: true }} />);
  expect(await screen.findByRole("tab", { name: title, selected: true })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "需求列表" })).not.toBeInTheDocument();
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/requirements",
    expect.objectContaining({ params: { query: { search: "", offset: 0, limit: 20, status } } }),
  ));
  expect(screen.queryByRole("combobox", { name: "需求状态" })).not.toBeInTheDocument();
});

it("shows claiming before approval and opens the related application", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({ data: { ...requirementFixture, status: "CLAIMING", claim: {
    application_id: 91, claimant_name: "测试承接人", claimed_at: "2026-10-12T00:00:00Z", application_status: "SUBMITTED",
  } }, response: new Response() });
  render(<RequirementDetail id={2} navigate={navigate} canClaim={false} />);
  expect(await screen.findByText("承接中", { selector: ".ant-tag" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看承接详情" }));
  expect(navigate).toHaveBeenCalledWith("/applications/91");
});

it("offers an optional deadline with the Ant Design date and time picker", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<RequirementCreate navigate={vi.fn()} canViewList canViewCreatedRecord />);
  const field = document.querySelector('[data-field-key="expires_at"]')!;
  expect(field.querySelector('.ant-picker')).toBeInTheDocument();
  expect(field.querySelector('[aria-required="true"]')).not.toBeInTheDocument();
});

it("confirms manual unpublish with a required trimmed reason and refreshes the state", async () => {
  const available = { ...requirementFixture, status: "AVAILABLE", can_unpublish: true, expires_at: null };
  get.mockResolvedValue({ data: available, response: new Response() });
  post.mockImplementation(() => {
    get.mockResolvedValue({ data: { ...available, status: "OFFLINE", can_unpublish: false, can_claim: false, unpublish_reason: "客户停止招募" }, response: new Response() });
    return Promise.resolve({ data: { ...available, status: "OFFLINE" }, response: new Response() });
  });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "下架需求" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/下架后不可承接/)).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "确认下架" }));
  expect(await within(dialog).findByText("请填写下架原因")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(within(dialog).getByLabelText("下架原因"), { target: { value: "  客户停止招募  " } });
  fireEvent.click(within(dialog).getByRole("button", { name: "确认下架" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/requirements/{requirement_id}/unpublish",
    expect.objectContaining({ params: { path: { requirement_id: requirementFixture.id } }, body: { version: requirementFixture.version, reason: "客户停止招募" } }),
  ));
  expect(await screen.findByText("已下架", { selector: ".ant-tag" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "下架需求" })).not.toBeInTheDocument();
});

it.each(["CLAIMED", "DRAFT", "OFFLINE"])("never offers unpublish for %s", async (status) => {
  get.mockResolvedValue({ data: { ...requirementFixture, status, can_unpublish: false }, response: new Response() });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim={false} />);
  await screen.findByRole("heading", { name: requirementFixture.name });
  expect(screen.queryByRole("button", { name: "下架需求" })).not.toBeInTheDocument();
});

it("filters offline requirements", async () => {
  render(<RequirementsList navigate={vi.fn()} />);
  expect(screen.queryByRole("heading", { name: "需求列表" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "创建需求" }).closest(".commercial-toolbar")).not.toBeNull();
  await screen.findByText("待补充需求");
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "需求状态" }));
  fireEvent.click(screen.getByText("已下架", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/requirements",
    expect.objectContaining({ params: { query: { search: "", offset: 0, limit: 20, status: "OFFLINE" } } }),
  ));
});

it("shows the deadline in Beijing time and a dash for missing deadlines", async () => {
  get.mockResolvedValue({
    data: { count: rows.length, items: [
      { ...rows[0], expires_at: "2027-01-02T10:00:00Z" },
      { ...rows[1], expires_at: null },
      rows[2],
    ] }, response: new Response(),
  });
  render(<RequirementsList navigate={vi.fn()} />);
  await screen.findByText("待补充需求");
  const headers = screen.getAllByRole("columnheader");
  const index = headers.findIndex((cell) => cell.textContent === "需求截止时间");
  expect(index).toBeGreaterThan(-1);
  const timedRow = screen.getByRole("row", { name: /待补充需求/ });
  const deadlineCell = within(timedRow).getAllByRole("cell")[index];
  expect(deadlineCell).toHaveTextContent("2027-01-02 18:00");
  expect(deadlineCell.querySelector("time")).toHaveAttribute("datetime", "2027-01-02T10:00:00Z");
  for (const name of ["可承接需求", "已承接需求"]) {
    const row = screen.getByRole("row", { name: new RegExp(name) });
    expect(within(row).getAllByRole("cell")[index]).toHaveTextContent("—");
  }
});

it("shows permitted current claim details and opens the related application", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({ data: { ...requirementFixture, status: "CLAIMED", claim: {
    application_id: 91, claimant_name: "承接人员甲", claimed_at: "2026-10-12T00:00:00Z", application_status: "SUBMITTED",
  } }, response: new Response() });
  render(<RequirementDetail id={2} navigate={navigate} canClaim={false} />);
  const summary = await screen.findByRole("region", { name: "承接信息" });
  expect(within(summary).getByText("承接人员甲")).toBeInTheDocument();
  expect(within(summary).getByText("2026-10-12 08:00")).toBeInTheDocument();
  expect(within(summary).getByText("待审核")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看承接详情" }));
  expect(navigate).toHaveBeenCalledWith("/applications/91");
});

it.each(["AVAILABLE", "CLAIMED"])("does not offer claim details for %s without a visible application", async (status) => {
  get.mockResolvedValue({ data: { ...requirementFixture, status, claim: null }, response: new Response() });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim={false} />);
  await screen.findByRole("heading", { name: requirementFixture.name });
  expect(screen.queryByRole("button", { name: "查看承接详情" })).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "承接信息" })).not.toBeInTheDocument();
});

it("keeps the requirement table layout visible while waiting for the list", () => {
  get.mockReturnValue(new Promise(() => {}));
  render(<RequirementsList navigate={vi.fn()} />);
  expect(screen.queryByRole("heading", { name: "需求列表" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "创建需求" }).closest(".commercial-toolbar")).not.toBeNull();
  expect(screen.getByRole("columnheader", { name: "需求 ID" })).toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "需求截止时间" })).toBeInTheDocument();
  expect(screen.getByRole("status", { name: "正在加载需求列表" })).toHaveAttribute("aria-busy", "true");
  expect(screen.queryByText("暂无需求")).not.toBeInTheDocument();
});

it("shows requirement statuses in one list and requests the selected status", async () => {
  get.mockImplementation((_path, config) => {
    const selectedStatus = config?.params?.query?.status;
    const items = selectedStatus === "AVAILABLE" ? [rows[1]] : rows;
    return Promise.resolve({
      data: { count: items.length, items },
      response: new Response(),
    });
  });
  render(<RequirementsList navigate={vi.fn()} />);

  expect(await screen.findByText("待补充需求")).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "可承接" })).toBeInTheDocument();

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "需求状态" }));
  fireEvent.click(screen.getByText("可承接", { selector: ".ant-select-item-option-content" }));

  await waitFor(() => {
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/annotation-projects/requirements",
      expect.objectContaining({
        params: { query: { search: "", offset: 0, limit: 20, status: "AVAILABLE" } },
      }),
    );
    expect(screen.getByText("可承接需求")).toBeInTheDocument();
    expect(screen.queryByText("待补充需求")).not.toBeInTheDocument();
  });
});

it("does not render removed business fields in the requirement pool", async () => {
  render(<RequirementsList navigate={vi.fn()} />);
  await screen.findByText("待补充需求");

  expect(screen.queryByText("白名单")).not.toBeInTheDocument();
  expect(screen.queryByText("项目招募不使用")).not.toBeInTheDocument();
});

it("shows the requirement ID in the requirement list", async () => {
  render(<RequirementsList navigate={vi.fn()} />);

  const firstRow = await screen.findByRole("row", { name: /待补充需求/ });
  expect(screen.getByRole("columnheader", { name: "需求 ID" })).toBeInTheDocument();
  expect(within(firstRow).getAllByRole("cell")[0]).toHaveTextContent("REQ-001");
});

it("distinguishes actionable and claimed requirements and hides the technical version column", async () => {
  render(<RequirementsList navigate={vi.fn()} />);
  await screen.findByRole("row", { name: /已承接需求/ });

  expect(screen.getByText("可承接", { selector: ".ant-tag" })).toHaveClass("ant-tag-processing");
  expect(screen.getByText("已承接", { selector: ".ant-tag" })).toHaveClass("ant-tag-default");
  expect(screen.queryByRole("columnheader", { name: "版本" })).not.toBeInTheDocument();
});

it("starts an application from an available PM requirement detail", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({
    data: { ...requirementFixture, ...rows[1], source_text: "", pricing_method: "按量" },
    response: new Response(),
  });
  post.mockResolvedValue({ data: { id: 9, status: "EDITING" }, response: new Response() });
  render(<RequirementDetail id={2} navigate={navigate} readOnly canClaim />);

  fireEvent.click(await screen.findByRole("button", { name: "发起立项申请" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/requirements/{requirement_id}/claim",
      expect.objectContaining({
        params: { path: { requirement_id: 2 } },
        body: { version: 1, idempotency_key: expect.any(String) },
      }),
    ),
  );
  expect(navigate).toHaveBeenCalledWith("/applications/9");
  expect(screen.queryByRole("button", { name: "编辑需求" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交校验" })).not.toBeInTheDocument();
  expect(screen.queryByText("原始需求文字")).not.toBeInTheDocument();
});

it("allows a PM to open the requirement detail route", async () => {
  get.mockResolvedValue({
    data: { ...requirementFixture, ...rows[1], source_text: "", pricing_method: "按量" },
    response: new Response(),
  });
  render(
    <BusinessPages
      path="/requirements/2"
      navigate={vi.fn()}
      userId={7}
      capabilities={{ ...legacyCapabilities,
        can_direct_create_project: false,
        can_view_projects: true,
        can_edit_projects: false,
        manage_all_projects: false,
        manage_customers: false,
        manage_people: false,
        manage_person_links: false,
        person_id: 5,
      }}
    />,
  );
  expect(await screen.findByRole("button", { name: "发起立项申请" })).toBeEnabled();
});

it("lets a linked administrator start an application from the editable requirement detail", async () => {
  get.mockResolvedValue({
    data: { ...requirementFixture, ...rows[1], can_edit: true, source_text: "客户原文", pricing_method: "按量" },
    response: new Response(),
  });
  post.mockResolvedValue({ data: { id: 12, status: "EDITING" }, response: new Response() });
  const navigate = vi.fn();
  render(
    <BusinessPages
      path="/requirements/2"
      navigate={navigate}
      userId={7}
      capabilities={{ ...legacyCapabilities,
        can_direct_create_project: false,
        can_view_projects: true,
        can_edit_projects: true,
        manage_all_projects: true,
        manage_customers: true,
        manage_people: true,
        manage_person_links: true,
        person_id: 5,
      }}
    />,
  );
  expect(await screen.findByRole("button", { name: "编辑需求" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/12"));
  expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/requirements/{requirement_id}/claim",
    expect.objectContaining({ body: { version: 1, idempotency_key: expect.any(String) } }),
  );
});

it("shows why an administrator without an internal person link cannot start an application", async () => {
  get.mockResolvedValue({
    data: { ...requirementFixture, ...rows[1], source_text: "客户原文", pricing_method: "按量" },
    response: new Response(),
  });
  render(
    <BusinessPages
      path="/requirements/2"
      navigate={vi.fn()}
      userId={7}
      capabilities={{ ...legacyCapabilities,
        can_direct_create_project: false,
        can_view_projects: true,
        can_edit_projects: true,
        manage_all_projects: true,
        manage_customers: true,
        manage_people: true,
        manage_person_links: true,
        person_id: null,
      }}
    />,
  );
  expect(await screen.findByText("无法发起立项，请核对权限和人员关联。")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "发起立项申请" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("does not diagnose a missing identity when a linked actor cannot claim", async () => {
  get.mockResolvedValue({ data: { ...requirementFixture, ...rows[1], can_claim: false }, response: new Response() });
  render(<BusinessPages path="/requirements/2" navigate={vi.fn()} userId={7} capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", person_id: 5, operations: { "annotation.view_available_requirements": true } }} />);
  expect(await screen.findByText("无法发起立项，请核对权限和人员关联。")).toBeInTheDocument();
  expect(screen.queryByText(/尚未关联有效的内部人员/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "发起立项申请" })).not.toBeInTheDocument();
});

it("reuses its claim key after a failed attempt", async () => {
  get.mockResolvedValue({
    data: { ...requirementFixture, ...rows[1], source_text: "", pricing_method: "按量" },
    response: new Response(),
  });
  post.mockRejectedValueOnce(new Error("需求已更新，请刷新后重试"));
  post.mockResolvedValueOnce({ data: { id: 9 }, response: new Response() });
  const navigate = vi.fn();
  render(<RequirementDetail id={2} navigate={navigate} readOnly canClaim />);
  fireEvent.click(await screen.findByRole("button", { name: "发起立项申请" }));
  expect(await screen.findByText("需求已更新，请刷新后重试")).toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
  // 已结束 loading 的按钮可能仍带退出动画图标；按稳定业务文案匹配，保留重试结果校验。
  const retry = screen.getByRole("button", { name: /发起立项申请$/ });
  expect(retry).toBeEnabled();
  fireEvent.click(retry);
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/9"));
  expect(post.mock.calls[1][1].body.idempotency_key).toBe(post.mock.calls[0][1].body.idempotency_key);
});

it("creates a requirement without optional pricing and preserves recognized source text", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({
    data: { count: 1, items: [{ id: 7, label: "CS · 原文客户" }] },
    response: new Response(),
  });
  post.mockResolvedValue({
    data: { id: 19, version: 1, status: "ACTIVE" },
    response: new Response(),
  });
  render(<RequirementCreate navigate={navigate} canViewList canViewCreatedRecord />);

  const source = "需求ID：REQ-2026-001\n项目名称：语音标注\n客户：原文客户\n业务类型：标注\n需求人数：12人\n人员画像：需有语音经验";
  fireEvent.change(screen.getByRole("textbox", { name: "需求原文" }), {
    target: { value: source },
  });
  fireEvent.click(screen.getByRole("button", { name: "识别填充" }));

  expect(await screen.findByDisplayValue("语音标注")).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "需求 ID" })).toHaveValue("REQ-2026-001");
  expect(screen.getByDisplayValue("标注")).toBeInTheDocument();
  expect(screen.getByDisplayValue("需有语音经验")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "创建需求" }));
  await waitFor(() => {
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/requirements",
      expect.objectContaining({
        body: expect.objectContaining({
          name: "语音标注",
          business_type: "标注",
          pricing_method: "",
          customer_id: 7,
          headcount: 12,
          source_text: source,
          requirement_code: "REQ-2026-001",
        }),
      }),
    );
  });
  expect(navigate).toHaveBeenCalledWith("/requirements/19");
}, 60000);

it("shows an identified customer's label even when it is outside the first option page", async () => {
  get.mockImplementation((_path: string, request?: { params?: { query?: { search?: string } } }) => Promise.resolve({
    data: request?.params?.query?.search === "后页客户"
      ? { count: 1, items: [{ id: 27, label: "KH000027 · 后页客户" }] }
      : { count: 30, items: [{ id: 1, label: "KH000001 · 首页客户" }] },
    response: new Response(),
  }));
  render(<RequirementCreate navigate={vi.fn()} canViewList canViewCreatedRecord />);
  fireEvent.change(screen.getByRole("textbox", { name: "需求原文" }), { target: { value: "客户：后页客户" } });
  fireEvent.click(screen.getByRole("button", { name: "识别填充" }));
  expect(await screen.findByText("KH000027 · 后页客户")).toBeInTheDocument();
  const select = document.querySelector('[data-field-key="customer_id"] .ant-select')!;
  fireEvent.mouseOver(select);
  fireEvent.click(select.querySelector('.ant-select-clear')!);
  expect(screen.queryByText("KH000027 · 后页客户")).not.toBeInTheDocument();
});

it("keeps hand-entered fields and does not choose an ambiguous customer", async () => {
  get.mockResolvedValue({
    data: {
      count: 2,
      items: [
        { id: 7, label: "C1 · 同名客户" },
        { id: 8, label: "C2 · 同名客户" },
      ],
    },
    response: new Response(),
  });
  render(<RequirementCreate navigate={vi.fn()} canViewList canViewCreatedRecord />);
  fireEvent.change(screen.getByRole("textbox", { name: "需求名称" }), {
    target: { value: "人工确认名称" },
  });
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '计价方式' }));
  fireEvent.click(await screen.findByText("包天", { exact: true, selector: ".ant-select-item-option-content" }));
  fireEvent.change(screen.getByRole("textbox", { name: "需求原文" }), {
    target: {
      value: "项目名称：识别名称\n客户：同名客户\n业务类型：标注\n计价方式：计件",
    },
  });
  fireEvent.click(screen.getByRole("button", { name: "识别填充" }));

  expect(screen.getByDisplayValue("人工确认名称")).toBeInTheDocument();
  expect(await screen.findByDisplayValue("标注")).toBeInTheDocument();
  expect(document.querySelector('[data-field-key="pricing_method"] .ant-select')!).toHaveTextContent("包天");
  fireEvent.click(screen.getByRole("button", { name: "创建需求" }));
  await waitFor(() => expect(screen.getAllByText("请选择客户").length).toBeGreaterThan(0));
  expect(post).not.toHaveBeenCalled();
}, 60000);

it("does not treat an option without a customer-name separator as an exact match", async () => {
  get.mockResolvedValue({
    data: { count: 1, items: [{ id: 7, label: "XX原文客户" }] },
    response: new Response(),
  });
  render(<RequirementCreate navigate={vi.fn()} canViewList canViewCreatedRecord />);
  fireEvent.change(screen.getByRole("textbox", { name: "需求原文" }), {
    target: { value: "客户：原文客户" },
  });
  fireEvent.click(screen.getByRole("button", { name: "识别填充" }));

  expect(await screen.findByText(/请手动选择客户/)).toBeInTheDocument();
}, 60000);

const availableDetail = {
  ...requirementFixture,
  ...rows[1],
  pricing_method: "按量",
  source_text: "只给 PMO 的客户原文",
};

it("keeps historical pricing readable and asks for a standard choice when editing", async () => {
  get.mockResolvedValue({ data: { ...availableDetail, can_edit: true }, response: new Response() });
  patch.mockImplementation(() => {
    const updated = { ...availableDetail, pricing_method: "包月", version: 2 };
    get.mockResolvedValue({ data: updated, response: new Response() });
    return Promise.resolve({ data: updated, response: new Response() });
  });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim={false} />);
  expect(await screen.findByText("按量", { exact: true })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "编辑需求" }));
  expect(screen.getByText("历史计价方式“按量”不在当前选项中，请重新选择后保存；原记录不会被自动转换。"))
    .toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存需求" }));
  expect(await screen.findByText("请选择有效的计价方式")).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "计价方式" }));
  fireEvent.click(screen.getByText("包月", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: "保存需求" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/requirements/{requirement_id}",
    expect.objectContaining({
      params: { path: { requirement_id: 2 } },
      body: expect.objectContaining({ pricing_method: "包月", version: 1, customer_id: 2 }),
    }),
  ));
  expect(await screen.findByText("包月")).toBeInTheDocument();
});

it("starts a real application from PM detail without exposing PMO controls or source text", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({ data: availableDetail, response: new Response() });
  post.mockResolvedValue({
    data: { id: 9, requirement_id: 2, status: "EDITING", version: 1 },
    response: new Response(),
  });

  render(<RequirementDetail id={2} navigate={navigate} readOnly canClaim />);
  const action = await screen.findByRole("button", { name: "发起立项申请" });
  expect(action).toBeEnabled();
  expect(screen.queryByText("只给 PMO 的客户原文")).not.toBeInTheDocument();
  expect(screen.queryByText("原始需求文字")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "编辑需求" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交校验" })).not.toBeInTheDocument();

  fireEvent.click(action);
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/requirements/{requirement_id}/claim",
    expect.objectContaining({
      params: { path: { requirement_id: 2 } },
      body: { version: 1, idempotency_key: expect.any(String) },
    }),
  ));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/9"));
});

it("reuses the claim key when the PM retries after a network failure", async () => {
  get.mockResolvedValue({ data: availableDetail, response: new Response() });
  post.mockRejectedValueOnce(new Error("网络中断")).mockResolvedValueOnce({
    data: { id: 9, requirement_id: 2, status: "EDITING", version: 1 },
    response: new Response(),
  });
  const navigate = vi.fn();
  render(<RequirementDetail id={2} navigate={navigate} readOnly canClaim />);

  fireEvent.click(await screen.findByRole("button", { name: "发起立项申请" }));
  expect(await screen.findByText("网络中断")).toBeInTheDocument();
  const retry = screen.getByRole("button", { name: /发起立项申请$/ });
  expect(retry).toBeEnabled();
  fireEvent.click(retry);
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.idempotency_key).toBe(post.mock.calls[0][1].body.idempotency_key);
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/9"));
});

it("renders and reuses a claim key without randomUUID", async () => {
  const getRandomValues = crypto.getRandomValues.bind(crypto);
  vi.stubGlobal("crypto", { getRandomValues });
  try {
    get.mockResolvedValue({ data: availableDetail, response: new Response() });
    post.mockRejectedValueOnce(new Error("网络中断")).mockResolvedValueOnce({
      data: { id: 9, requirement_id: 2, status: "EDITING", version: 1 },
      response: new Response(),
    });
    const navigate = vi.fn();
    render(<RequirementDetail id={2} navigate={navigate} readOnly canClaim />);

    fireEvent.click(await screen.findByRole("button", { name: "发起立项申请" }));
    expect(await screen.findByText("网络中断")).toBeInTheDocument();
    const retry = screen.getByRole("button", { name: /发起立项申请$/ });
    expect(retry).toBeEnabled();
    fireEvent.click(retry);
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    const firstKey = post.mock.calls[0][1].body.idempotency_key;
    expect(firstKey).toMatch(/^claim-2-[0-9a-f]+$/);
    expect(post.mock.calls[1][1].body.idempotency_key).toBe(firstKey);
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/9"));
  } finally {
    vi.unstubAllGlobals();
  }
});

it("shows a claim conflict and keeps the PM on requirement detail", async () => {
  get.mockResolvedValue({ data: availableDetail, response: new Response() });
  post.mockResolvedValue({
    error: { detail: "需求已被承接" },
    response: new Response(null, { status: 409 }),
  });
  const navigate = vi.fn();
  render(<RequirementDetail id={2} navigate={navigate} readOnly canClaim />);

  fireEvent.click(await screen.findByRole("button", { name: "发起立项申请" }));
  expect(await screen.findByText(/需求已被承接/)).toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
});

it("preserves PMO editing without a separate submit step", async () => {
  get.mockResolvedValue({
    data: { ...availableDetail, status: "INCOMPLETE", can_edit: true, can_submit: true, can_claim: false },
    response: new Response(),
  });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim />);

  fireEvent.click(await screen.findByRole("tab", { name: "原始需求" }));
  expect(await screen.findByText("只给 PMO 的客户原文")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "编辑需求" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "提交校验" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "刷新需求" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "发起立项申请" })).not.toBeInTheDocument();
});

it("shows staffing and delivery targets together while protecting the original request", async () => {
  get.mockResolvedValue({ data: { ...requirementFixture, headcount: 12,
    personnel_profile: "熟悉复杂文本评估，能够清晰说明判断依据。", personnel_level: "中级", accepts_part_time: false,
    target_accuracy: "准确率 98%", rule_document_url: "https://example.com/rules", source_text: "私有原文",
  }, response: new Response() });
  render(<RequirementDetail id={1} navigate={vi.fn()} canClaim={false} readOnly />);
  expect(await screen.findByRole("tab", { name: "需求与交付", selected: true })).toBeInTheDocument();
  expect(screen.getByText("熟悉复杂文本评估，能够清晰说明判断依据。")).toBeVisible();
  expect(within(screen.getByRole("region", { name: "需求概况" })).getByText("12 人")).toBeVisible();
  expect(screen.getByRole("region", { name: "资源排期" })).toBeVisible();
  expect(screen.queryByRole("tab", { name: "原始需求" })).not.toBeInTheDocument();
  expect(screen.queryByText(/需求版本|客户编号/)).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "资源与交付" })).not.toBeInTheDocument();
  expect(await screen.findByText("准确率 98%")).toBeVisible();
  expect(screen.getByRole("link", { name: "打开规则文档" })).toHaveAttribute("href", "https://example.com/rules");
});

it("allows an empty revision seven unpublish reason and refreshes relist capability", async () => {
  const available = { ...requirementFixture, flow_revision: 7, status: "AVAILABLE", can_unpublish: true };
  get.mockResolvedValue({ data: available, response: new Response() });
  post.mockImplementation(() => {
    get.mockResolvedValue({ data: { ...available, status: "OFFLINE", can_unpublish: false, can_relist: true }, response: new Response() });
    return Promise.resolve({ data: { ...available, status: "OFFLINE" }, response: new Response() });
  });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "下架需求" }));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "确认下架" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/requirements/{requirement_id}/unpublish",
    expect.objectContaining({ body: { version: requirementFixture.version, reason: "" } }),
  ));
  expect(await screen.findByRole("button", { name: "重新上架" })).toBeInTheDocument();
  expect(screen.getByText(/^手动下架$/)).toBeInTheDocument();
  expect(screen.queryByText(/手动下架：/)).not.toBeInTheDocument();
});

it("displays customer name and code instead of raw customer_id in requirement edit mode", async () => {
  get.mockResolvedValue({
    data: {
      ...availableDetail,
      customer_id: 99,
      customer_name: "杭州星云数据",
      customer_code: "CUST-099",
      can_edit: true,
    },
    response: new Response(),
  });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "编辑需求" }));
  expect(await screen.findByText("客户（不可修改）")).toBeInTheDocument();
  expect(screen.getByDisplayValue("杭州星云数据 · CUST-099")).toBeDisabled();
  expect(screen.queryByText(/客户编号：99/)).not.toBeInTheDocument();
});

it("rechecks controlled relist through the API and displays refreshed capabilities", async () => {
  const offline = { ...requirementFixture, flow_revision: 7, status: "OFFLINE", can_relist: true };
  get.mockResolvedValue({ data: offline, response: new Response() });
  post.mockImplementation(() => {
    get.mockResolvedValue({ data: { ...offline, status: "AVAILABLE", can_relist: false, can_claim: false }, response: new Response() });
    return Promise.resolve({ data: { ...offline, status: "AVAILABLE" }, response: new Response() });
  });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim />);
  fireEvent.click(await screen.findByRole("button", { name: "重新上架" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/requirements/{requirement_id}/relist",
    expect.objectContaining({ body: { version: requirementFixture.version } }),
  ));
  await waitFor(() => expect(screen.queryByRole("button", { name: "重新上架" })).not.toBeInTheDocument());
  expect(screen.queryByRole("button", { name: "发起立项申请" })).not.toBeInTheDocument();
});

it("refreshes a revision seven requirement after a relist conflict", async () => {
  const offline = { ...requirementFixture, flow_revision: 7, status: "OFFLINE", can_relist: true };
  get.mockResolvedValue({ data: offline, response: new Response() });
  post.mockImplementation(() => {
    get.mockResolvedValue({ data: { ...offline, can_relist: false }, response: new Response() });
    return Promise.resolve({ error: { message: "需求已更新" }, response: new Response(null, { status: 409 }) });
  });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "重新上架" }));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  expect(screen.queryByRole("button", { name: "重新上架" })).not.toBeInTheDocument();
});

it("guides revision seven legacy mode away from ordinary direct creation", async () => {
  render(<BusinessPages path="/projects/new" navigate={vi.fn()} userId={1} capabilities={{
    ...legacyCapabilities, can_pmo_ordinary_initiate: false, can_direct_create_project: false,
    operations: { "annotation.direct_create_project": true, "annotation.view_application": true },
  }} />);
  expect(await screen.findByRole("button", { name: "前往立项申请" })).toBeInTheDocument();
  expect(screen.queryByLabelText("项目 PM")).not.toBeInTheDocument();
});


it("allows correcting a duplicate requirement name without reopening the editor", async () => {
  const detail = { ...availableDetail, can_edit: true, pricing_method: "包时" };
  get.mockResolvedValue({ data: detail, response: new Response() });
  patch.mockResolvedValueOnce({ error: { detail: "需求名称已存在，请使用其他名称" }, response: new Response(null, { status: 409 }) })
    .mockResolvedValueOnce({ data: { ...detail, name: "新的唯一需求名称", version: 2 }, response: new Response() });
  render(<RequirementDetail id={2} navigate={vi.fn()} canClaim={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "编辑需求" }));
  fireEvent.click(screen.getByRole("button", { name: "保存需求" }));
  await waitFor(() => expect(screen.getByText("需求名称已存在，请使用其他名称")).toBeVisible());
  fireEvent.change(screen.getByRole("textbox", { name: "需求名称" }), { target: { value: "新的唯一需求名称" } });
  expect(screen.getByRole("button", { name: "保存需求" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "保存需求" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(2));
});


it("refreshes a disabled customer after rejection without losing the entered requirement", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({ data: { count: 1, items: [{ id: 7, label: "CS · 原文客户" }] }, response: new Response() });
  post.mockImplementation(async () => {
    get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
    return { error: { detail: "客户已停用，请重新选择" }, response: new Response(null, { status: 422 }) };
  });
  render(<RequirementCreate navigate={navigate} canViewList canViewCreatedRecord />);
  fireEvent.change(screen.getByRole("textbox", { name: "需求原文" }), { target: { value: "项目名称：语音标注\n客户：原文客户\n业务类型：标注" } });
  fireEvent.click(screen.getByRole("button", { name: "识别填充" }));
  await screen.findByDisplayValue("语音标注");
  await waitFor(() => expect(document.querySelector('[data-field-key="customer_id"]')).toHaveTextContent("原文客户"));
  fireEvent.click(screen.getByRole("button", { name: "创建需求" }));
  await screen.findByText("客户已停用，请重新选择");
  expect(screen.getByDisplayValue("语音标注")).toBeVisible();
  await waitFor(() => expect(document.querySelector('[data-field-key="customer_id"]')).not.toHaveTextContent("原文客户"));
  expect(navigate).not.toHaveBeenCalled();
});
