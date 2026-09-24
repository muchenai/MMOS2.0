import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { App as AntdApp } from "antd";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";
import { RequirementsList } from "./RequirementsPage";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, POST: post },
}));

const rows = [
  {
    id: 1,
    name: "待补充需求",
    customer_id: 1,
    business_type: "语音",
    confidentiality_level: "内部",
    status: "INCOMPLETE",
    version: 1,
  },
  {
    id: 2,
    name: "可承接需求",
    customer_id: 2,
    business_type: "文本",
    confidentiality_level: "内部",
    pricing_method: "计件",
    source_text: "面向生活服务场景的评测",
    status: "AVAILABLE",
    version: 1,
  },
];

const project = {
  project_id: 9,
  project_name: "语音质检专项",
  project_code: "ZJ20260910922",
  customer_id: 2,
  customer_name: "字节",
  pm_id: 3,
  pm_name: "陈默",
  business_type: "标采",
  confidentiality_level: "内部",
  purpose: "语音通话数据质检",
  requirement_id: 3,
  requirement_name: "语音质检专项",
  status: "ACCEPTING",
  created_at: "2026-09-18T13:20:00",
  updated_at: "2026-09-20T09:30:00",
  version: 1,
  can_edit: false,
  can_reassign: false,
  can_void: false,
  management_document_url: "",
  key_progress: "",
  remarks: "",
  parent: null,
  started_on: null,
  ended_on: null,
};

function renderList(ui: ReactNode) {
  return render(<AntdApp>{ui}</AntdApp>);
}

beforeEach(() => {
  vi.resetAllMocks();
  get.mockResolvedValue({
    data: { count: rows.length, items: rows },
    response: new Response(),
  });
});

it("shows the reference lists and hides draft controls", async () => {
  renderList(<RequirementsList navigate={vi.fn()} />);

  expect(screen.getByRole("heading", { name: "可承接需求" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: /可承接需求/ })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: /已承接项目记录/ })).toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: /草稿/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: /待补充/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /创建需求/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /保存草稿/ })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /新建需求/ })).toBeInTheDocument();

  expect(await screen.findByRole("button", { name: "可承接需求" })).toBeInTheDocument();
  expect(screen.queryByText("待补充需求")).not.toBeInTheDocument();
  expect(screen.getByText("面向生活服务场景的评测")).toBeInTheDocument();
});

it("does not render removed business fields in the requirement pool", async () => {
  renderList(<RequirementsList navigate={vi.fn()} />);
  await screen.findByRole("button", { name: "可承接需求" });

  expect(screen.queryByText("白名单")).not.toBeInTheDocument();
  expect(screen.queryByText("项目招募不使用")).not.toBeInTheDocument();
});

it("recognizes pasted text and blocks publish until a customer is selected", async () => {
  renderList(<RequirementsList navigate={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: /新建需求/ }));

  expect(screen.queryByRole("button", { name: /保存草稿/ })).not.toBeInTheDocument();
  expect(
    screen.getByText(/计价方式属于普通需求字段，不作为发布阻断条件/),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByPlaceholderText("请粘贴或填写原始需求文字……"), {
    target: {
      value: "项目名称：豆包小程序人评；业务类型：标注；客户：字节；计价方式：计件",
    },
  });
  fireEvent.click(screen.getByRole("button", { name: /开始识别/ }));

  expect(await screen.findByDisplayValue("豆包小程序人评")).toBeInTheDocument();
  expect(screen.getByDisplayValue("标注")).toBeInTheDocument();
  expect(screen.getByDisplayValue("字节")).toBeInTheDocument();
  expect(screen.getByDisplayValue("计件")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /确认并发布/ }));

  expect(
    await screen.findByText("请在客户字段下方选择已有客户。只填写名称不会自动创建客户。"),
  ).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("publishes after the customer is chosen even when the name was not recognized", async () => {
  get.mockImplementation((path: string) =>
    Promise.resolve({
      data: String(path).includes("/options/customers")
        ? { count: 1, items: [{ id: 7, label: "KH000001 · 合成验收客户" }] }
        : { count: 0, items: [] },
      response: new Response(),
    }),
  );
  post.mockImplementation((path: string) =>
    Promise.resolve({
      data: String(path).endsWith("/submit")
        ? { id: 9, version: 2, status: "AVAILABLE" }
        : { id: 9, version: 1, status: "ACTIVE", name: "豆包小程序人评" },
      response: new Response(),
    }),
  );
  renderList(<RequirementsList navigate={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: /新建需求/ }));
  fireEvent.change(screen.getByPlaceholderText("请粘贴或填写原始需求文字……"), {
    target: { value: "项目名称：豆包小程序人评；业务类型：标注" },
  });
  fireEvent.click(screen.getByRole("button", { name: /开始识别/ }));
  expect(await screen.findByDisplayValue("豆包小程序人评")).toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("KH000001 · 合成验收客户"));
  expect(screen.getByDisplayValue("合成验收客户")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /确认并发布/ }));

  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post).toHaveBeenNthCalledWith(
    1,
    "/api/v1/annotation-projects/requirements",
    expect.objectContaining({
      body: expect.objectContaining({
        name: "豆包小程序人评",
        business_type: "标注",
        customer_id: 7,
      }),
    }),
  );
});

it("publishes a recognized requirement after the customer matches", async () => {
  get.mockImplementation((path: string) =>
    Promise.resolve({
      data: String(path).includes("/options/customers")
        ? { count: 1, items: [{ id: 7, label: "BYTEDANCE · 字节" }] }
        : { count: 1, items: [rows[1]] },
      response: new Response(),
    }),
  );
  post.mockImplementation((path: string) =>
    Promise.resolve({
      data: String(path).endsWith("/submit")
        ? { id: 9, version: 2, status: "AVAILABLE" }
        : { id: 9, version: 1, status: "ACTIVE", name: "豆包小程序人评" },
      response: new Response(),
    }),
  );
  renderList(<RequirementsList navigate={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: /新建需求/ }));
  fireEvent.change(screen.getByPlaceholderText("请粘贴或填写原始需求文字……"), {
    target: {
      value: "项目名称：豆包小程序人评；业务类型：标注；客户：字节；计价方式：计件",
    },
  });
  fireEvent.click(screen.getByRole("button", { name: /开始识别/ }));
  expect(await screen.findByDisplayValue("豆包小程序人评")).toBeInTheDocument();
  await waitFor(() =>
    expect(
      screen.queryByText("请选择客户主数据，识别出的名称不会自动创建客户。"),
    ).not.toBeInTheDocument(),
  );
  fireEvent.click(screen.getByRole("button", { name: /确认并发布/ }));

  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post).toHaveBeenNthCalledWith(
    1,
    "/api/v1/annotation-projects/requirements",
    expect.objectContaining({
      body: expect.objectContaining({
        name: "豆包小程序人评",
        business_type: "标注",
        customer_id: 7,
        pricing_method: "计件",
        source_text: expect.stringContaining("豆包小程序人评"),
      }),
    }),
  );
  expect(post).toHaveBeenNthCalledWith(
    2,
    "/api/v1/annotation-projects/requirements/{requirement_id}/submit",
    expect.objectContaining({
      params: { path: { requirement_id: 9 } },
      body: { version: 1 },
    }),
  );
});

it("lists undertaken projects from the project register", async () => {
  get.mockImplementation((path: string) =>
    Promise.resolve({
      data: String(path).endsWith("/projects")
        ? { count: 1, items: [project] }
        : { count: 1, items: [rows[1]] },
      response: new Response(),
    }),
  );
  renderList(<RequirementsList navigate={vi.fn()} />);
  fireEvent.click(screen.getByRole("tab", { name: /已承接项目记录/ }));

  expect(await screen.findByText("ZJ20260910922")).toBeInTheDocument();
  expect(screen.getByText("陈默")).toBeInTheDocument();
  expect(screen.getByText("验收中")).toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "发起立项时间" })).toBeInTheDocument();
});

it("lets a PM claim an available requirement without draft controls", async () => {
  const navigate = vi.fn();
  post.mockResolvedValue({ data: { id: 41 }, response: new Response() });
  renderList(
    <RequirementsList
      navigate={navigate}
      readOnly
      availableOnly
      title="可承接需求"
    />,
  );

  expect(screen.getByRole("heading", { name: "可承接需求" })).toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: /草稿/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: /已承接项目记录/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /创建需求/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /新建需求/ })).not.toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "可承接需求" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /发起立项申请/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "可承接需求" }));
  fireEvent.click(await screen.findByRole("button", { name: /发起立项申请/ }));

  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/requirements/{requirement_id}/claim",
      expect.objectContaining({
        params: { path: { requirement_id: 2 } },
        body: expect.objectContaining({ version: 1 }),
      }),
    ),
  );
  expect(navigate).toHaveBeenCalledWith("/applications/41");
});
