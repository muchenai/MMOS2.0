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
vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    outputApi: { save, upload, preview, config: loadConfig, sourceOptions },
  };
});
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
it("keeps the source actions available after field preview", async () => {
  preview.mockResolvedValue({ actual_columns: ["实际产量"], canonical_columns: ["产出量"], suggested_mapping: {}, field_mapping: {}, missing_columns: ["产出量"] });
  render(<AppProviders><OutputSourceForm config={{ ...config, status: "CONFIGURED", metric_version: 1, table_url: "https://tenant.feishu.cn/sheets/doc?sheet=s1" }} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "预览字段" }));
  const mapping = await screen.findByRole("combobox", { name: "字段映射：产出量" });
  await waitFor(() => expect(screen.getByRole("button", { name: /预览字段/ })).toBeEnabled());
  expect(mapping).toBeEnabled();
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
it("shows fully matched preview rows and confirms a successful source save", async () => {
  const url = "https://tenant.feishu.cn/sheets/doc?sheet=s1";
  const onSaved = vi.fn();
  preview.mockResolvedValue({
    actual_columns: ["日期", "产出量"],
    canonical_columns: ["日期", "产出量"],
    mapped_columns: ["日期", "产出量"],
    field_mapping: {}, suggested_mapping: {}, missing_columns: [],
  });
  save.mockResolvedValue({});
  render(<AppProviders><OutputSourceForm config={{ ...config, table_url: url }} onSaved={onSaved} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "预览字段" }));
  expect(await screen.findByRole("rowheader", { name: "日期" })).toBeVisible();
  expect(screen.getByRole("rowheader", { name: "产出量" })).toBeVisible();
  const saveButton = screen.getByRole("button", { name: /保存产出配置/ });
  await waitFor(() => expect(saveButton).toBeEnabled());
  fireEvent.click(saveButton);
  await waitFor(() => expect(screen.getByText("产出配置已保存")).toBeVisible());
  expect(save).toHaveBeenCalledWith(12, {
    version: 3, kind: "FEISHU", mapping_confirmed: false,
    table_url: url, file_id: null, sheet_name: "",
  });
  expect(onSaved).toHaveBeenCalledOnce();
});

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

const workbook = "https://company.feishu.cn/sheets/book";
const sheetOptions = [
  { label: "标注", canonical_url: workbook + "?sheet=s1", resource_kind: "SHEETS", document_id: "book", table_id: "s1", view_id: "" },
  { label: "质检", canonical_url: workbook + "?sheet=s2", resource_kind: "SHEETS", document_id: "book", table_id: "s2", view_id: "" },
];

it.each(["读取子表或视图", "预览字段", "保存产出配置"])("requires a choice when %s discovers multiple sheets", async action => {
  sourceOptions.mockResolvedValue({ options: sheetOptions });
  preview.mockResolvedValue({ actual_columns: [], canonical_columns: [], suggested_mapping: {} });
  save.mockResolvedValue({});
  render(<AppProviders><OutputSourceForm config={config} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const input = screen.getByLabelText("飞书产出表格链接");
  const saveButton = screen.getByRole("button", { name: "保存产出配置" });
  const previewButton = screen.getByRole("button", { name: "预览字段" });
  const readButton = screen.getByRole("button", { name: "读取子表或视图" });
  fireEvent.change(input, { target: { value: workbook } });
  fireEvent.click(screen.getByRole("button", { name: action }));
  const select = await screen.findByRole("combobox", { name: "选择子表或视图" });
  expect(screen.getByText("请选择子表或视图")).toBeVisible();
  expect(screen.queryByText("标注")).not.toBeInTheDocument();
  await waitFor(() => expect(saveButton).not.toHaveClass("ant-btn-loading"));
  fireEvent.click(saveButton);
  await waitFor(() => expect(saveButton).not.toHaveClass("ant-btn-loading"));
  expect(preview).not.toHaveBeenCalled();
  expect(save).not.toHaveBeenCalled();

  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("质检", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(previewButton);
  await screen.findByText("已匹配 0");
  expect(preview).toHaveBeenCalledWith(12, expect.objectContaining({ table_url: workbook + "?sheet=s2" }));
  sourceOptions.mockResolvedValue({ options: [...sheetOptions].reverse() });
  await waitFor(() => expect(readButton).not.toHaveClass("ant-btn-loading"));
  fireEvent.click(readButton);
  await waitFor(() => expect(sourceOptions).toHaveBeenCalledTimes(2));
  fireEvent.click(saveButton);
  fireEvent.click(saveButton);
  await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  expect(save).toHaveBeenCalledWith(12, expect.objectContaining({ table_url: workbook + "?sheet=s2" }));

  await waitFor(() => expect(saveButton).not.toHaveClass("ant-btn-loading"));
  fireEvent.change(input, { target: { value: "https://company.feishu.cn/sheets/another" } });
  expect(screen.queryByLabelText("选择子表或视图")).not.toBeInTheDocument();
  expect(screen.queryByText("已匹配 0")).not.toBeInTheDocument();
  fireEvent.click(saveButton);
  expect(await screen.findByText("请选择子表或视图")).toBeVisible();
  expect(save).toHaveBeenCalledTimes(1);
});

it("prevents a startup draft from binding an unselected sheet", async () => {
  sourceOptions.mockResolvedValue({ options: sheetOptions });
  const draft = createRef<OutputSourceDraft>();
  render(<AppProviders><OutputSourceForm config={config} draftRef={draft} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("飞书产出表格链接"), { target: { value: workbook } });
  await act(async () => { await expect(draft.current!.getDraft()).rejects.toThrow("请选择子表或视图"); });
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "选择子表或视图" }));
  fireEvent.click(await screen.findByText("质检", { selector: ".ant-select-item-option-content" }));
  await expect(draft.current!.getDraft()).resolves.toMatchObject({ table_url: workbook + "?sheet=s2" });
  expect(save).not.toHaveBeenCalled();
});

it("asks again when the only available sheet becomes one of several", async () => {
  sourceOptions.mockResolvedValueOnce({ options: [sheetOptions[0]] }).mockResolvedValue({ options: sheetOptions });
  render(<AppProviders><OutputSourceForm config={{ ...config, table_url: workbook }} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const read = screen.getByRole("button", { name: "读取子表或视图" });
  const saveButton = screen.getByRole("button", { name: "保存产出配置" });
  fireEvent.click(read);
  await screen.findByText("标注");
  await waitFor(() => expect(read).not.toHaveClass("ant-btn-loading"));
  fireEvent.click(read);
  expect(await screen.findByText("请选择子表或视图")).toBeVisible();
  fireEvent.click(saveButton);
  await waitFor(() => expect(saveButton).not.toHaveClass("ant-btn-loading"));
  expect(save).not.toHaveBeenCalled();
});

it.each(["读取子表或视图", "保存产出配置"])("requires the owning Base table when %s finds the same view ID twice", async action => {
  const base = "https://company.feishu.cn/base/book";
  const options = ["t1", "t2"].map(table => ({
    label: table, canonical_url: base + "?table=" + table + "&view=v", resource_kind: "BASE",
    document_id: "book", table_id: table, view_id: "v",
  }));
  sourceOptions.mockResolvedValue({ options });
  save.mockResolvedValue({});
  render(<AppProviders><OutputSourceForm config={{ ...config, table_url: base + "?view=v" }} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const saveButton = screen.getByRole("button", { name: "保存产出配置" });
  fireEvent.click(screen.getByRole("button", { name: action }));
  expect(await screen.findByText("请选择子表或视图")).toBeVisible();
  await waitFor(() => expect(saveButton).not.toHaveClass("ant-btn-loading"));
  fireEvent.click(saveButton);
  await waitFor(() => expect(saveButton).not.toHaveClass("ant-btn-loading"));
  expect(save).not.toHaveBeenCalled();
  fireEvent.mouseDown(screen.getByLabelText("选择子表或视图"));
  fireEvent.click(await screen.findByText("t2", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(saveButton);
  await waitFor(() => expect(save).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledWith(12, expect.objectContaining({ table_url: options[1].canonical_url }));
});

it.each([
  ["https://company.feishu.cn/wiki/node?sheet=s2&from=share", sheetOptions[1]],
  ["https://company.feishu.cn/base/base1?view=v2", {
    label: "产出 / 质检", canonical_url: "https://company.feishu.cn/base/base1?table=t1&view=v2",
    resource_kind: "BASE", document_id: "base1", table_id: "t1", view_id: "v2",
  }],
] as const)("keeps the explicit link %s and its mapping after reading choices", async (url, option) => {
  sourceOptions.mockResolvedValue({ options: [option] });
  const draft = createRef<OutputSourceDraft>();
  render(<AppProviders><OutputSourceForm config={{ ...config, table_url: url, field_mapping: { 产出量: "实际产量" } }} draftRef={draft} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "读取子表或视图" }));
  await screen.findByText(option.label);
  expect(screen.getByText("确认使用以上字段映射")).toBeVisible();
  expect(await draft.current!.getDraft()).toBeNull();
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

it("rejects an old draft response even when the original link was re-entered", async () => {
  let finish!: (value: unknown) => void;
  sourceOptions.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const draft = createRef<OutputSourceDraft>();
  render(<AppProviders><OutputSourceForm config={config} draftRef={draft} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const input = screen.getByLabelText("飞书产出表格链接");
  fireEvent.change(input, { target: { value: workbook } });
  const rejected = expect(draft.current!.getDraft()).rejects.toThrow("来源已变更");
  await waitFor(() => expect(sourceOptions).toHaveBeenCalledOnce());
  fireEvent.change(input, { target: { value: workbook + "other" } });
  fireEvent.change(input, { target: { value: workbook } });
  await act(async () => {
    finish({ options: [sheetOptions[0]] });
    await rejected;
  });
  expect(screen.queryByLabelText("选择子表或视图")).not.toBeInTheDocument();
  expect(screen.queryByText(/来源已变更/)).not.toBeInTheDocument();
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
  sourceOptions.mockResolvedValue({ options: [{
    label: "产出 / 质检", canonical_url: "https://company.feishu.cn/base/abc?table=tbl1&view=vew1",
    resource_kind: "BASE", document_id: "abc", table_id: "tbl1", view_id: "vew1",
  }] });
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
  expect(screen.getByRole("tab", { name: "已匹配（1）" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("tab", { name: "未匹配（0）" })).toHaveAttribute("aria-disabled", "true");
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
  expect(screen.getByRole("tab", { name: "未匹配（3）" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("rowheader", { name: "日期" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "已匹配（1）" }));
  expect(screen.queryByRole("combobox", { name: "字段映射：产出量" })).not.toBeInTheDocument();
  expect(screen.getByRole("rowheader", { name: "日期" })).toBeVisible();
  expect(screen.queryByRole("combobox", { name: "字段映射：日期" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "未匹配（3）" }));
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

it("runs the 3-step wizard with live required-field clearing, step back-navigation, and confirmation checklist", async () => {
  const url = "https://tenant.feishu.cn/sheets/doc?sheet=s1";
  const onSaved = vi.fn();
  preview.mockResolvedValue({
    actual_columns: ["日期", "实际产量"],
    canonical_columns: ["日期", "产出量"],
    mapped_columns: ["日期"],
    missing_columns: ["产出量"],
    missing_required_columns: ["产出量"],
    field_mapping: {},
    suggested_mapping: { 产出量: "实际产量" },
  });
  save.mockResolvedValue({});
  const savedConfig: OutputConfig = { ...config, table_url: url };
  render(
    <AppProviders>
      <OutputSourceForm
        config={savedConfig}
        savedConfig={savedConfig}
        onSaved={onSaved}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );

  // Step 1 shows 3-step progress bar, guidance banner, primary preview CTA, and optional quick-save.
  expect(screen.getByText("选择产出来源")).toBeVisible();
  expect(screen.getByText("预览与表头映射")).toBeVisible();
  expect(screen.getByText("确认并保存")).toBeVisible();
  expect(screen.getByRole("button", { name: "跳过预览直接保存" })).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "下一步：预览字段" }));
  expect(await screen.findByText("缺少必填字段")).toBeVisible();
  expect(screen.getByText("发现 1 个可对应的字段名称")).toBeVisible();

  // Adopting suggestion clears the required-field warning immediately.
  fireEvent.click(screen.getByRole("button", { name: "采用建议映射" }));
  expect(screen.queryByText("缺少必填字段")).not.toBeInTheDocument();
  expect(screen.getByText(/已选择 1 项自定义表头映射/)).toBeVisible();

  // Move to Step 3: confirmation checklist + checkbox required before save.
  fireEvent.click(screen.getByRole("button", { name: "下一步：确认配置" }));
  expect(screen.getByText("手动表头映射清单（共 1 项）")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "保存产出配置" }));
  expect(await screen.findByText("请确认使用以上字段映射")).toBeVisible();
  expect(save).not.toHaveBeenCalled();

  // Go back to Step 2 and return to Step 3 preserving selected mapping.
  fireEvent.click(screen.getByRole("button", { name: "上一步：调整映射" }));
  expect(screen.getByText("待确认映射")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "下一步：确认配置" }));

  fireEvent.click(screen.getByLabelText("确认使用以上字段映射"));
  fireEvent.click(screen.getByRole("button", { name: "保存产出配置" }));
  await waitFor(() =>
    expect(save).toHaveBeenCalledWith(
      12,
      expect.objectContaining({
        table_url: url,
        field_mapping: { 产出量: "实际产量" },
        mapping_confirmed: true,
      }),
    ),
  );
  expect(onSaved).toHaveBeenCalledOnce();
});

it.each([
  ["工号", "员工编号"],
  ["人员类型", "任职类别"],
])("allows %s alone to satisfy the identity requirement without reloading the preview", async (target, source) => {
  const required = ["日期", "姓名", "项目名称", "工作类型", "出勤工时"];
  const identities = ["工号", "人员类型"];
  const savedConfig = { ...config, table_url: "https://tenant.feishu.cn/sheets/doc?sheet=s1" };
  preview.mockResolvedValue({
    actual_columns: [...required, source],
    canonical_columns: [...required, ...identities],
    required_columns: required,
    mapped_columns: required,
    missing_columns: identities,
    missing_required_columns: identities,
    field_mapping: {},
    suggested_mapping: {},
  });
  save.mockResolvedValue({});
  render(<AppProviders>
    <OutputSourceForm config={savedConfig} savedConfig={savedConfig} onSaved={vi.fn()} onDenied={vi.fn()} />
  </AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "下一步：预览字段" }));
  fireEvent.click(await screen.findByRole("button", { name: "下一步：确认配置" }));
  expect(screen.getByRole("button", { name: "保存产出配置" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "上一步：调整映射" }));
  fireEvent.mouseDown(screen.getByLabelText(`字段映射：${target}`));
  fireEvent.click(await screen.findByText(source, { selector: ".ant-select-item-option-content" }));
  expect(screen.queryByText("缺少必填字段")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "下一步：确认配置" }));
  fireEvent.click(screen.getByLabelText("确认使用以上字段映射"));
  fireEvent.click(screen.getByRole("button", { name: "保存产出配置" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(12, expect.objectContaining({
    field_mapping: { [target]: source }, mapping_confirmed: true,
  })));
  expect(preview).toHaveBeenCalledOnce();
});

it("hides success banner and disables save on wizard step 3 when required columns remain unmatched", async () => {
  const url = "https://tenant.feishu.cn/sheets/doc?sheet=s1";
  preview.mockResolvedValue({
    actual_columns: ["日期", "实际产量"],
    canonical_columns: ["日期", "产出量"],
    mapped_columns: ["日期"],
    missing_columns: ["产出量"],
    missing_required_columns: ["产出量"],
    field_mapping: {},
    suggested_mapping: { 产出量: "实际产量" },
  });
  const savedConfig: OutputConfig = { ...config, table_url: url };
  render(
    <AppProviders>
      <OutputSourceForm
        config={savedConfig}
        savedConfig={savedConfig}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );

  fireEvent.click(screen.getByRole("button", { name: "下一步：预览字段" }));
  expect(await screen.findByText("缺少必填字段")).toBeVisible();

  // Advance directly to Step 3 while required column is still unmatched.
  fireEvent.click(screen.getByRole("button", { name: "下一步：确认配置" }));
  expect(screen.getByText("仍有必填字段未匹配")).toBeVisible();
  expect(screen.queryByText(/无需手动确认表头映射/)).not.toBeInTheDocument();
  expect(screen.queryByText(/点击「保存产出配置」即可生效/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "保存产出配置" })).toBeDisabled();

  // Return to Step 2, adopt suggested mapping, then verify Step 3 re-enables saving.
  fireEvent.click(screen.getByRole("button", { name: "上一步：调整映射" }));
  fireEvent.click(screen.getByRole("button", { name: "采用建议映射" }));
  fireEvent.click(screen.getByRole("button", { name: "下一步：确认配置" }));
  expect(screen.queryByText("仍有必填字段未匹配")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "保存产出配置" })).toBeEnabled();
});

it("falls back to step 1 with error if initialStep=mapping auto-preview fails", async () => {
  preview.mockRejectedValueOnce(new Error("源表暂不可访问"));
  const configured: OutputConfig = {
    ...config,
    status: "CONFIGURED",
    table_url: "https://tenant.feishu.cn/sheets/doc?sheet=s1",
  };
  render(
    <AppProviders>
      <OutputSourceForm
        config={configured}
        savedConfig={configured}
        initialStep="mapping"
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  expect(await screen.findByText("源表暂不可访问")).toBeVisible();
  expect(screen.getByLabelText("飞书产出表格链接")).toBeVisible();
  const nextButton = screen.getByRole("button", { name: /下一步：预览字段/ });
  await waitFor(() => expect(nextButton).not.toHaveClass("ant-btn-loading"));
  expect(nextButton).toBeEnabled();
});
