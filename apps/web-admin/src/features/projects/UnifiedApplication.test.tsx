import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { applicationFixture } from "../../test/fixtures";
import { ApplicationDetail } from "./ApplicationDetail";
import { UnifiedApplication } from "./UnifiedApplication";
import TodoPage from "../todos/TodoPage";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const application = {
  ...applicationFixture, id: 9, flow_revision:7, initiation_source:"DIRECT_INITIATION",
  project_type:"ORDINARY" as const, version: 2, requirement_id: null,
  can_edit:true, can_approve:true, can_return:true, can_review:true,
  snapshot:{ project_name:"提交稿", customer_id:3, pm_id:4, task_type:"标注",
    quotation_timing:"DEFERRED_BEFORE_ACCEPTANCE", requires_trial:false, auto_create_feishu_group:false },
};

beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => ok(path.endsWith("/attachments") ? [] : { count:0, items:[] }));
  post.mockResolvedValue(ok(application));
});

it("saves an incomplete PM draft with source text kept on the same application", async () => {
  const navigate = vi.fn();
  render(<UnifiedApplication navigate={navigate} allowChildren />);
  fireEvent.change(screen.getByLabelText("需求原文"), {target:{value:"项目名称：需要核对的需求"}});
  fireEvent.click(screen.getByRole("button",{name:"识别并填充"}));
  fireEvent.click(screen.getByRole("button",{name:"保存草稿"}));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/applications/unified", {
    body:expect.objectContaining({ action:"SAVE", initiation_entry:"PM", requires_trial:true,
      quotation_timing:"BEFORE_START", requirement_input:expect.objectContaining({name:"需要核对的需求"}) }),
  }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/9"));
});

it("lets the PM replace an inaccessible reference with a new inline requirement", async () => {
  const draft = {
    ...application, requirement_id: 27, source_requirement_id: 27, source_requirement_version: 4,
    requirement_input: { name: "旧需求", source_text: "原件不可改写" }, can_submit: true,
  };
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/applications/{application_id}")) return ok(post.mock.calls.length ? application : draft);
    if (path.endsWith("/requirements/{requirement_id}"))
      return { error: { detail: "原引用不能访问" }, response: new Response(null, { status: 403 }) };
    return ok(path.endsWith("/attachments") ? [] : { count: 0, items: [] });
  });
  render(<ApplicationDetail navigate={vi.fn()} id={9} enableUnified />);
  await screen.findByText("原引用不能访问");
  expect(screen.getByRole("button", { name: "保存草稿" })).toBeDisabled();
  fireEvent.click(screen.getByRole("radio", { name: "同单新填" }));
  const text = await screen.findByLabelText("需求原文");
  expect(text).toHaveValue("");
  expect(text).not.toHaveAttribute("readonly");
  fireEvent.change(text, { target: { value: "新材料" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), {
    body: expect.objectContaining({
      application_id: 9, version: 2, action: "SAVE", source_requirement_id: null,
      requirement_input: expect.objectContaining({ source_text: "新材料", name: "" }),
    }),
  }));
  expect(get.mock.calls.filter(([path]) => path.endsWith("/requirements/{requirement_id}"))).toHaveLength(1);
});

it("keeps a bound inline original read-only after a return", () => {
  render(<UnifiedApplication navigate={vi.fn()} application={{
    ...application, status: "RETURNED", requirement_id: 27, can_submit: true,
    requirement_input: { name: "已提交", source_text: "已绑定原件" },
  }} />);
  expect(screen.queryByRole("radio", { name: "引用历史" })).toBeNull();
  expect(screen.getByLabelText("需求原文")).toHaveAttribute("readonly");
  expect(screen.getByRole("button", { name: "提交审核" })).toBeEnabled();
});

it.each([false, true])("separates permission to edit and finish a draft (PMO %s)", pmo => {
  const action = pmo ? "确认立项" : "提交审核";
  const { rerender } = render(<UnifiedApplication navigate={vi.fn()} application={application} pmo={pmo} />);
  expect(screen.getByRole("button", { name: "保存草稿" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: action })).toBeNull();
  rerender(<UnifiedApplication navigate={vi.fn()} application={{
    ...application, can_submit: !pmo, can_direct_initiate: pmo,
  }} pmo={pmo} />);
  expect(screen.getByRole("button", { name: action })).toBeEnabled();
});

it("checks the create-page operation before offering submission", () => {
  const { rerender } = render(<UnifiedApplication navigate={vi.fn()} canSubmitNew={false} />);
  expect(screen.queryByRole("button", { name: "提交审核" })).toBeNull();
  expect(screen.getByRole("button", { name: "保存草稿" })).toBeEnabled();
  rerender(<UnifiedApplication navigate={vi.fn()} canSubmitNew />);
  expect(screen.getByRole("button", { name: "提交审核" })).toBeEnabled();
});

it("keeps PMO choices on reopening, including a cancelled group", async () => {
  render(<UnifiedApplication navigate={vi.fn()} pmo application={{...application, initiation_entry:"PMO"}} />);
  expect(screen.getByRole("checkbox",{name:"自动创建飞书项目群"})).not.toBeChecked();
  fireEvent.click(screen.getByRole("button",{name:"保存草稿"}));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), {
    body:expect.objectContaining({ auto_create_feishu_group:false, requires_trial:false,
      quotation_timing:"DEFERRED_BEFORE_ACCEPTANCE",version:2 }),
  }));
});

it("submits only the review diff and explanation without either switch", async () => {
  const task = { id:99, application_id:9,type:"PROJECT_INITIATION",title:"立项审核",status:"PENDING",
    round:1,can_review:true, submitted_snapshot:application.snapshot,
    application:{...application,can_edit:false,review_editable_fields:["project_name"]},
  };
  get.mockImplementation(async (path:string) => ok(path.includes("todos/{task_id}") ? task : path.endsWith("/attachments") ? [] : { count:0,items:[] }));
  render(<TodoPage path="/todos/99" navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button",{name:"修改申请"}));
  expect(screen.queryByRole("radio",{name:"是"})).toBeNull();
  fireEvent.change(screen.getByRole("textbox",{name:"项目名称"}),{target:{value:"最终稿"}});
  fireEvent.click(screen.getByRole("button",{name:"保存修改并通过"}));
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox",{name:"修改说明"}),{target:{value:"名称修正"}});
  fireEvent.click(screen.getByRole("button",{name:"保存修改并通过"}));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/approvals/todos/{task_id}/review",
    expect.objectContaining({body:expect.objectContaining({business_changes:{project_name:"最终稿"},edit_reason:"名称修正"})})));
});


it("keeps a PMO attachment in a draft without inventing a source requirement", async () => {
  render(<UnifiedApplication pmo navigate={vi.fn()} application={{ ...application,
    initiation_entry: "PMO", pending_attachment_file_ids: [77], requirement_input: null,
  }} />);
  expect(screen.getByText("附件 77")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), {
    body: expect.objectContaining({ action: "SAVE", append_attachment_file_ids: [77], requirement_input: null }),
  }));
});

it("routes PMO force-withdrawal on a submitted subproject application to force-withdraw", async () => {
  const subproject = {
    ...application,
    project_type: "SUBPROJECT" as const,
    parent_id: 5,
    parent_name: "主项目",
    status: "SUBMITTED" as const,
    can_edit: false,
    can_withdraw: false,
    can_force_withdraw: true,
  };
  post.mockResolvedValueOnce(ok({ ...subproject, status: "WITHDRAWN", can_force_withdraw: false }));
  render(<UnifiedApplication child navigate={vi.fn()} application={subproject} />);
  fireEvent.click(screen.getByRole("button", { name: "强制撤回申请" }));
  fireEvent.change(screen.getByRole("textbox", { name: "强制撤回原因" }), { target: { value: "  主项目范围调整  " } });
  fireEvent.click(screen.getByRole("button", { name: "确认撤回" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/force-withdraw",
    { params: { path: { application_id: 9 } }, body: { version: 2, reason: "主项目范围调整" } },
  ));
});

it("shows muted read-only inheritance note instead of red error alerts for legacy rev7 subproject personnel", () => {
  const legacySubproject = {
    ...application,
    initiation_source: "" as const,
    project_type: "SUBPROJECT" as const,
    parent_id: 5,
    parent_name: "主项目A",
    can_edit: true,
    snapshot: {
      ...application.snapshot,
      pa_name: [{ id: 1, name: "甲PA", employee_no: "E01" }],
      qa_lead_name: [{ id: 2, name: "乙QA", employee_no: "E02" }],
      deputy_pm_name: "丙代理",
      mentor_pm_name: "丁带教",
    },
  };
  render(<UnifiedApplication child navigate={vi.fn()} application={legacySubproject} />);
  expect(screen.getAllByText("子项目人员资料继承自主项目")).toHaveLength(4);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "重试选项" })).not.toBeInTheDocument();
  expect(get).not.toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/people-options",
    expect.anything(),
  );
});

it("switches process preset back to 自定义 when trial or quotation switches deviate manually", () => {
  render(<UnifiedApplication child navigate={vi.fn()} allowChildren />);
  const quickRadio = screen.getByRole("radio", { name: "快捷子项目" });
  const customRadio = screen.getByRole("radio", { name: "自定义" });
  expect(quickRadio).toBeChecked();
  // Manually toggle 是否延迟报价 to 是
  const yesRadios = screen.getAllByRole("radio", { name: "是" });
  fireEvent.click(yesRadios[1]);
  expect(customRadio).toBeChecked();
  expect(quickRadio).not.toBeChecked();
});

it("displays business customer_code instead of database customer_id in original requirement summary", () => {
  const readonlyApp = {
    ...application,
    status: "SUBMITTED" as const,
    can_edit: false,
    snapshot: { ...application.snapshot, customer_id: 46, customer_code: "KH000039", customer_name: "客户甲" },
    requirement_input: {
      requirement_code: "REQ-00000341",
      customer_id: 46,
      customer_code: "KH000039",
      name: "主流程需求",
      business_type: "标注",
    },
  };
  render(<UnifiedApplication navigate={vi.fn()} application={readonlyApp} />);
  const label = screen.getByText("需求客户编号");
  const valueCell = label.closest("th")!.nextElementSibling!;
  expect(valueCell).toHaveTextContent("KH000039");
  expect(valueCell).not.toHaveTextContent("46");
});

it("falls back to matching snapshot customer_code and never exposes raw database customer_id", () => {
  const { rerender } = render(
    <UnifiedApplication
      navigate={vi.fn()}
      application={{
        ...application,
        status: "SUBMITTED",
        can_edit: false,
        snapshot: { ...application.snapshot, customer_id: 46, customer_code: "KH000039" },
        requirement_input: { requirement_code: "REQ-1", customer_id: 46, name: "需求A" },
      }}
    />,
  );
  expect(screen.getByText("需求客户编号").closest("th")!.nextElementSibling).toHaveTextContent("KH000039");

  rerender(
    <UnifiedApplication
      navigate={vi.fn()}
      application={{
        ...application,
        status: "SUBMITTED",
        can_edit: false,
        snapshot: { ...application.snapshot, customer_id: 99, customer_code: "KH000099" },
        requirement_input: { requirement_code: "REQ-2", customer_id: 46, name: "需求B" },
      }}
    />,
  );
  const fallbackCell = screen.getByText("需求客户编号").closest("th")!.nextElementSibling!;
  expect(fallbackCell).toHaveTextContent("—");
  expect(fallbackCell).not.toHaveTextContent("46");
});
