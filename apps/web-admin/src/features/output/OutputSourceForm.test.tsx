import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { createRef } from "react";
import { AppProviders } from "../../app/AppProviders";
import { ApiError } from "../projects/api";
import type { OutputConfig } from "./api";
import { OutputSourceForm, type OutputSourceDraft } from "./OutputSourceForm";
const { save, upload, preview, loadConfig, sourceOptions } = vi.hoisted(() => ({
  save: vi.fn(),
  upload: vi.fn(),
  preview: vi.fn(),
  loadConfig: vi.fn(),
  sourceOptions: vi.fn(),
}));
vi.mock("./api", () => ({
  outputApi: { save, upload, preview, config: loadConfig, sourceOptions },
}));
const config: OutputConfig = {
  quantity_basis: "OUTPUT",
  metric_version: 0,
  field_mapping: {},
  collection_status: "NOT_CONNECTED",
  schema_status: "NOT_READ",
  schema_error_code: "",
  sync_ready: false,
  document_id: "",
  table_id: "",
  view_id: "",
  resource_kind: "",
  logical_source_id: "",
  project_id: 12,
  version: 3,
  kind: "FEISHU",
  table_url: "",
  can_edit: true,
  status: "UNCONFIGURED",
  missing_columns: [],
  present_columns: [],
  validated_at: null,
  file_id: null,
  file_name: "",
  sheet_name: "",
};
it("offers an independent quantity basis setting for an existing source", async () => {
  render(<AppProviders><OutputSourceForm config={{ ...config, status: "CONFIGURED", quantity_basis: "OUTPUT", metric_version: 1 }} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("combobox", { name: "产量统计口径" })).toBeVisible();
  expect(screen.getByRole("button", { name: "保存统计口径" })).toBeDisabled();
});
it("locks explicit source controls while the statistic basis has unsaved changes and unlocks when restored", async () => {
  preview.mockResolvedValue({ actual_columns: ["实际产量"], canonical_columns: ["产出量"], suggested_mapping: {}, field_mapping: {}, missing_columns: ["产出量"] });
  render(<AppProviders><OutputSourceForm config={{ ...config, status: "CONFIGURED", metric_version: 1, table_url: "https://tenant.feishu.cn/sheets/doc?sheet=s1" }} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "预览字段" }));
  const mapping = await screen.findByRole("combobox", { name: "字段映射：产出量" });
  await waitFor(() => expect(screen.getByRole("button", { name: /预览字段/ })).toBeEnabled());
  expect(mapping).toBeEnabled();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "产量统计口径" }));
  fireEvent.click(await screen.findByText("有效产量", { selector: ".ant-select-item-option-content" }));
  expect(mapping).toBeDisabled();
  expect(screen.getByRole("button", { name: "停用来源" })).toBeDisabled();
  expect(screen.getByRole("button", { name: /保存产出配置/ })).toBeDisabled();
  expect(screen.getByRole("button", { name: "保存统计口径" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "停用来源" }));
  expect(save).not.toHaveBeenCalled();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "产量统计口径" }));
  fireEvent.click(await screen.findByText("产出量", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(mapping).toBeEnabled());
  expect(screen.getByRole("button", { name: "停用来源" })).toBeEnabled();
  expect(screen.getByRole("button", { name: /保存产出配置/ })).toBeEnabled();
});
it("resolves a default Base view before saving and retains values after failure", async () => {
  sourceOptions.mockResolvedValue({ options: [{ label: "产出 / 默认视图", canonical_url: "https://company.feishu.cn/base/abc?table=tbl1&view=vew1" }] });
  save.mockRejectedValue(new Error("来源暂时不可用"));
  render(
    <AppProviders>
      <OutputSourceForm config={config} onSaved={vi.fn()} onDenied={vi.fn()} />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("飞书产出表格链接"), {
    target: { value: "https://company.feishu.cn/base/abc" },
  });
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await screen.findByText("来源暂时不可用");
  expect(save).toHaveBeenCalledWith(12, expect.objectContaining({ table_url: "https://company.feishu.cn/base/abc?table=tbl1&view=vew1" }));
  fireEvent.change(screen.getByLabelText("飞书产出表格链接"), {
    target: {
      value: "https://company.feishu.cn/base/abc?table=tbl1&view=vew1",
    },
  });
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await screen.findByText("来源暂时不可用");
  expect(screen.getByLabelText("飞书产出表格链接")).toHaveValue(
    "https://company.feishu.cn/base/abc?table=tbl1&view=vew1",
  );
  await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
});

beforeEach(() => vi.clearAllMocks());
it("explains computed preview scope and history protection", async () => {
  preview.mockResolvedValue({
    read_mode: "CALCULATED", actual_columns: ["工号", "日期", "项目名称"],
    canonical_columns: ["工号", "日期", "项目名称"], mapped_columns: ["工号", "日期", "项目名称"],
    missing_columns: [], field_mapping: {}, suggested_mapping: {},
  });
  render(<AppProviders><OutputSourceForm config={{ ...config, table_url: "https://tenant.feishu.cn/sheets/doc?sheet=s" }} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "预览字段" }));
  expect(await screen.findByText("公式引用表 · 读取当前子表计算结果")).toBeInTheDocument();
  expect(screen.getByText(/同步时校验完整计算结果/)).toBeInTheDocument();
});
it("shows document-required field gaps separately from optional fields", async () => {
  preview.mockResolvedValue({
    actual_columns: ["日期", "姓名", "项目名称", "工作类型", "工号", "产出量"],
    canonical_columns: ["日期", "姓名", "项目名称", "工作类型", "出勤工时", "工号", "产出量"],
    required_columns: ["日期", "姓名", "项目名称", "工作类型", "出勤工时"],
    mapped_columns: ["日期", "姓名", "项目名称", "工作类型", "工号", "产出量"],
    missing_columns: ["出勤工时"],
    missing_required_columns: ["出勤工时"],
    field_mapping: {},
    suggested_mapping: {},
  });
  render(<AppProviders><OutputSourceForm config={{ ...config, table_url: "https://tenant.feishu.cn/sheets/doc?sheet=s" }} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "预览字段" }));
  expect(await screen.findByText("缺少必填字段")).toBeVisible();
  expect(screen.getAllByText("出勤工时").length).toBeGreaterThan(0);
});
it("returns no output draft after a source edit is restored", async () => {
  const draft = createRef<OutputSourceDraft>();
  const dirty = vi.fn();
  render(<AppProviders><OutputSourceForm config={config} draftRef={draft} onDirtyChange={dirty} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const input = screen.getByLabelText("飞书产出表格链接");
  fireEvent.change(input, { target: { value: "https://tenant.feishu.cn/sheets/new?sheet=s2" } });
  await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(true));
  fireEvent.change(input, { target: { value: "" } });
  expect(await draft.current!.getDraft()).toBeNull();
  await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(false));
});
it("does not make an unchanged mapping dirty by confirming it", async () => {
  const draft = createRef<OutputSourceDraft>();
  render(<AppProviders><OutputSourceForm config={{ ...config, table_url: "https://tenant.feishu.cn/sheets/book?sheet=s1", field_mapping: { 产出量: "实际产量" } }} draftRef={draft} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByLabelText("确认使用以上字段映射"));
  expect(await draft.current!.getDraft()).toBeNull();
});

it("pins the default chosen for preview when options later reorder", async () => {
  const options = [
    { label: "标注", canonical_url: "https://company.feishu.cn/sheets/book?sheet=s1" },
    { label: "质检", canonical_url: "https://company.feishu.cn/sheets/book?sheet=s2" },
  ];
  sourceOptions.mockResolvedValue({ options });
  preview.mockResolvedValue({ actual_columns: [], canonical_columns: [], suggested_mapping: {} });
  save.mockResolvedValue({});
  render(<AppProviders><OutputSourceForm config={config} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("飞书产出表格链接"), { target: { value: "https://company.feishu.cn/sheets/book" } });
  fireEvent.click(screen.getByRole("button", { name: "预览字段" }));
  await waitFor(() => expect(preview).toHaveBeenCalledWith(12, expect.objectContaining({ table_url: options[0].canonical_url })));
  await screen.findByText("已匹配 0");
  sourceOptions.mockResolvedValue({ options: [...options].reverse() });
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(12, expect.objectContaining({ table_url: options[0].canonical_url })));
  expect(sourceOptions).toHaveBeenCalledTimes(1);
});

it("defaults the workbook selection and allows switching before save", async () => {
  sourceOptions.mockResolvedValue({ options: [
    { label: "标注", canonical_url: "https://company.feishu.cn/sheets/book?sheet=s1", resource_kind: "SHEETS", document_id: "book", table_id: "s1", view_id: "" },
    { label: "质检", canonical_url: "https://company.feishu.cn/sheets/book?sheet=s2", resource_kind: "SHEETS", document_id: "book", table_id: "s2", view_id: "" },
  ] });
  save.mockResolvedValue({});
  render(<AppProviders><OutputSourceForm config={config} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("飞书产出表格链接"), { target: { value: "https://company.feishu.cn/sheets/book" } });
  fireEvent.click(screen.getByRole("button", { name: "读取子表或视图" }));
  const select = await screen.findByLabelText("选择子表或视图");
  expect(await screen.findByText("标注")).toBeInTheDocument();
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("质检", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(12, expect.objectContaining({ table_url: "https://company.feishu.cn/sheets/book?sheet=s2" })));
});

it("ignores source options from a URL that was edited during the request", async () => {
  let resolve!: (value: unknown) => void;
  sourceOptions.mockImplementation(() => new Promise(value => { resolve = value; }));
  render(<AppProviders><OutputSourceForm config={config} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const input = screen.getByLabelText("飞书产出表格链接");
  fireEvent.change(input, { target: { value: "https://company.feishu.cn/sheets/old" } });
  fireEvent.click(screen.getByRole("button", { name: "读取子表或视图" }));
  await waitFor(() => expect(sourceOptions).toHaveBeenCalledTimes(1));
  fireEvent.change(input, { target: { value: "https://company.feishu.cn/sheets/new" } });
  await act(async () => resolve({ options: [{ label: "过期子表", canonical_url: "https://company.feishu.cn/sheets/old?sheet=s1" }] }));
  expect(screen.queryByLabelText("选择子表或视图")).not.toBeInTheDocument();
  expect(input).toHaveValue("https://company.feishu.cn/sheets/new");
});
it("blocks duplicate uploads and saving until upload completes", async () => {
  let resolve!: (value: { file_id: number; original_name: string }) => void;
  upload.mockImplementation(
    () =>
      new Promise((value) => {
        resolve = value;
      }),
  );
  const fileConfig: OutputConfig = { ...config, kind: "FILE" };
  render(
    <AppProviders>
      <OutputSourceForm
        config={fileConfig}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  const input = screen.getByLabelText("上传产出文件");
  fireEvent.change(input, {
    target: { files: [new File(["工号,日期"], "output.csv")] },
  });
  fireEvent.change(input, {
    target: { files: [new File(["工号,日期"], "other.csv")] },
  });
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  expect(upload).toHaveBeenCalledTimes(1);
  expect(save).not.toHaveBeenCalled();
  await act(async () => resolve({ file_id: 19, original_name: "output.csv" }));
  expect(await screen.findByText("output.csv")).toBeInTheDocument();
});
it("clears on upload revocation and rejects a response after unmount", async () => {
  const deny = vi.fn(),
    saved = vi.fn();
  upload.mockRejectedValue(new ApiError(403, "权限已撤销"));
  const view = render(
    <AppProviders>
      <OutputSourceForm
        config={{ ...config, kind: "FILE" }}
        onSaved={saved}
        onDenied={deny}
      />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("上传产出文件"), {
    target: { files: [new File(["a"], "output.csv")] },
  });
  await waitFor(() => expect(deny).toHaveBeenCalledTimes(1));
  view.unmount();
  let resolve!: (value: unknown) => void;
  save.mockImplementation(
    () =>
      new Promise((value) => {
        resolve = value;
      }),
  );
  const next = render(
    <AppProviders>
      <OutputSourceForm
        config={{
          ...config,
          table_url: "https://company.feishu.cn/sheets/doc?sheet=sheet1",
        }}
        onSaved={saved}
        onDenied={deny}
      />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  next.unmount();
  await act(async () => resolve({}));
  expect(saved).not.toHaveBeenCalled();
});

it("accepts a Base view without a table parameter and confirms disable with frozen version", async () => {
  save.mockResolvedValue({});
  const saved = vi.fn();
  render(
    <AppProviders>
      <OutputSourceForm
        config={{
          ...config,
          status: "CONFIGURED",
          table_url: "https://company.feishu.cn/base/abc?view=vew1",
        }}
        onSaved={saved}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await waitFor(() =>
    expect(save).toHaveBeenCalledWith(12, {
      version: 3,
      kind: "FEISHU",
      mapping_confirmed: false,
      file_id: null,
      sheet_name: "",
      table_url: "https://company.feishu.cn/base/abc?view=vew1",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "停用来源" }));
  fireEvent.click(await screen.findByRole("button", { name: /确\s*定/ }));
  await waitFor(() =>
    expect(save).toHaveBeenLastCalledWith(12, {
      version: 3,
      kind: "FEISHU",
      mapping_confirmed: false,
      file_id: null,
      sheet_name: "",
      table_url: "",
    }),
  );
});

it("keeps internal file IDs hidden and shows a missing-file validation message", async () => {
  render(
    <AppProviders>
      <OutputSourceForm
        config={{ ...config, kind: "FILE", file_id: 19, file_name: "产出.csv" }}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  expect(
    screen.queryByRole("textbox", { name: "产出文件" }),
  ).not.toBeInTheDocument();
  expect(screen.getByDisplayValue("19")).not.toBeVisible();
});

it("previews aliases without choosing them and requires explicit mapping confirmation", async () => {
  preview.mockResolvedValue({
    actual_columns: ["实际产量"],
    canonical_columns: ["产出量"],
    mapped_columns: [],
    missing_columns: ["产出量"],
    field_mapping: {},
    suggested_mapping: { 产出量: "实际产量" },
  });
  render(
    <AppProviders>
      <OutputSourceForm
        config={{
          ...config,
          table_url: "https://company.feishu.cn/sheets/doc?sheet=s1",
        }}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "预览字段" }));
  await screen.findByText("建议：实际产量");
  fireEvent.mouseDown(screen.getByLabelText("字段映射：产出量"));
  fireEvent.click(
    await screen.findByText("实际产量", {
      selector: ".ant-select-item-option-content",
    }),
  );
  expect(screen.getByLabelText("字段映射：产出量")).toBeVisible();
  expect(screen.getByText("待确认映射")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await screen.findByText("请确认使用以上字段映射");
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(screen.getByLabelText("确认使用以上字段映射"));
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await waitFor(() =>
    expect(save).toHaveBeenCalledWith(
      12,
      expect.objectContaining({
        field_mapping: { 产出量: "实际产量" },
        mapping_confirmed: true,
      }),
    ),
  );
});

it("refreshes a conflicted version while preserving the entered replacement source", async () => {
  save.mockRejectedValueOnce(new ApiError(409, "配置已更新"));
  loadConfig.mockResolvedValue({ ...config, version: 4 });
  render(
    <AppProviders>
      <OutputSourceForm
        config={{
          ...config,
          table_url: "https://company.feishu.cn/sheets/new?sheet=s1",
        }}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await screen.findByText(/配置已更新/);
  fireEvent.click(screen.getByRole("button", { name: "刷新并保留输入" }));
  await waitFor(() =>
    expect(screen.queryByText(/配置已更新/)).not.toBeInTheDocument(),
  );
  expect(loadConfig).toHaveBeenCalled();
  await waitFor(() => expect(screen.getByRole("button", { name: /保存产出配置/ })).not.toHaveClass("ant-btn-loading"));
  expect(screen.getByLabelText("飞书产出表格链接")).toHaveValue(
    "https://company.feishu.cn/sheets/new?sheet=s1",
  );
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await waitFor(() =>
    expect(save).toHaveBeenLastCalledWith(
      12,
      expect.objectContaining({
        version: 4,
        table_url: "https://company.feishu.cn/sheets/new?sheet=s1",
      }),
    ),
  );
});

it("shows skipped columns and adopts suggestions only on request with confirmation", async () => {
  save.mockResolvedValue({});
  preview.mockResolvedValue({
    actual_columns: ["日期", "实际产量", "子项目", "备注"],
    canonical_columns: ["日期", "产出量", "子项目标识", "子项目名称"],
    mapped_columns: ["日期"],
    missing_columns: ["产出量", "子项目标识", "子项目名称"],
    field_mapping: {},
    suggested_mapping: { 产出量: "实际产量" },
  });
  render(
    <AppProviders>
      <OutputSourceForm
        config={{ ...config, table_url: "https://company.feishu.cn/sheets/doc?sheet=s1" }}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "预览字段" }));
  expect(await screen.findByText("已匹配 1")).toBeVisible();
  expect(screen.getByText("待确认 1")).toBeVisible();
  expect(screen.getByText("缺失 2")).toBeVisible();
  expect(screen.getByText("未使用 3")).toBeVisible();
  expect(screen.queryByText("跳过列：实际产量、子项目、备注")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看列名详情" }));
  expect(screen.getByText("跳过列：实际产量、子项目、备注")).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "系统字段" })).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "来源列" })).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "状态" })).toBeVisible();
  expect(screen.queryByLabelText("字段映射：日期")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "展开已匹配字段（1）" }));
  expect(screen.getByLabelText("字段映射：日期")).toBeVisible();
  expect(screen.queryByLabelText("确认使用以上字段映射")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "采用建议映射" }));
  expect(screen.getByText("跳过列：子项目、备注")).toBeVisible();
  expect(screen.getByText("已匹配列：日期、产出量")).toBeVisible();
  expect(screen.getByLabelText("确认使用以上字段映射")).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await screen.findByText("请确认使用以上字段映射");
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(screen.getByLabelText("确认使用以上字段映射"));
  fireEvent.click(screen.getByRole("button", { name: /保存产出配置/ }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(12, expect.objectContaining({
    field_mapping: { 产出量: "实际产量" }, mapping_confirmed: true,
  })));
});
it("explains a project app configuration failure during source preview", async () => {
  preview.mockRejectedValue(new ApiError(503, "feishu_app_not_configured"));
  const denied = vi.fn();
  render(<AppProviders><OutputSourceForm config={{ ...config, table_url: "https://tenant.feishu.cn/sheets/doc?sheet=s" }} onSaved={vi.fn()} onDenied={denied} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "预览字段" }));
  expect(await screen.findByText(/项目飞书应用未配置/)).toBeVisible();
  expect(denied).not.toHaveBeenCalled();
});
