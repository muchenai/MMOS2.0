import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { HistoricalProjectImport } from "./HistoricalProjectImport";
import { ProjectList } from "./ProjectList";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const candidate = (index: number) => ({ row_key: `row-${index}`, project_code: `SYN-${index}`, project_name: `合成项目${index}`, pm_id: null, source_url: "https://example.com/source", source_label: "合成批次", hold_reason: index >= 139 ? "需人工核对" : "", selected: index < 139 });
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation(async (path: string) => ok(path.endsWith("/capabilities") ? { allowed: true } : path.endsWith("/pm-options") ? { count: 1, items: [{ id: 42, label: "E042 · 合成经理" }] } : path.includes("options/customers") ? { count: 1, items: [{ id: 7, label: "字节合成客户" }] } : { count: 0, items: [] }));
  post.mockImplementation(async (_path: string, request: { body: { rows: ReturnType<typeof candidate>[] } }) => {
    const rows = request.body.rows.map(row => ({ ...row, pm_label: row.pm_id ? "E042 · 合成经理" : "", issues: row.hold_reason ? [row.hold_reason] : row.pm_id ? [] : ["请选择 PM"] }));
    const selected = rows.filter(row => row.selected);
    return ok({ rows, ready_count: selected.filter(row => !row.issues.length).length, blocked_count: selected.filter(row => row.issues.length).length, selected_count: selected.length, confirmation_token: selected.length && selected.every(row => !row.issues.length) ? "signed-preview" : null });
  });
});
async function upload(count = 1) {
  const file = new File([JSON.stringify({ rows: Array.from({ length: count }, (_, index) => candidate(index)) })], "synthetic.json", { type: "application/json" });
  Object.defineProperty(file, "text", { value: async () => JSON.stringify({ rows: Array.from({ length: count }, (_, index) => candidate(index)) }) });
  fireEvent.change(screen.getByLabelText("候选 JSON 文件"), { target: { files: [file] } });
  await screen.findByText("合成项目0");
}
async function chooseCustomer() {
  fireEvent.mouseDown(screen.getByLabelText("导入客户"));
  fireEvent.click(await screen.findByText("字节合成客户（ID 7）"));
}
async function assignSelected() {
  fireEvent.mouseDown(screen.getByLabelText("批量选择 PM"));
  fireEvent.click((await screen.findAllByText("E042 · 合成经理")).find(element => element.classList.contains("ant-select-item-option-content"))!);
  fireEvent.click(screen.getByRole("button", { name: "应用到所选候选" }));
}
it("hides the import entry when the server denies import capability", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/capabilities") ? { allowed: false } : { count: 0, items: [] }));
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  expect(screen.queryByRole("button", { name: "历史项目导入" })).not.toBeInTheDocument();
});
it("opens the import page when the server allows the capability", async () => {
  const navigate = vi.fn();
  render(<ProjectList manageAll={false} navigate={navigate} userId={7} />);
  fireEvent.click(await screen.findByRole("button", { name: "历史项目导入" }));
  expect(navigate).toHaveBeenCalledWith("/projects/historical-import");
});
it("refuses direct access when import capability is denied", async () => {
  get.mockResolvedValue(ok({ allowed: false }));
  render(<HistoricalProjectImport navigate={vi.fn()} />);
  expect(await screen.findByText("当前无权导入历史项目")).toBeInTheDocument();
  expect(screen.queryByLabelText("候选 JSON 文件")).not.toBeInTheDocument();
});
it("provides a Chinese file action and keeps the loaded filename visible after resetting the native picker", async () => {
  render(<HistoricalProjectImport navigate={vi.fn()} />);
  expect(await screen.findByRole("button", { name: "选择候选文件" })).toBeVisible();
  expect(screen.getByLabelText("候选 JSON 文件")).not.toBeVisible();
  await upload();
  expect(screen.getByText("已载入 synthetic.json")).toBeVisible();
  expect(screen.getByLabelText("候选 JSON 文件")).toHaveValue("");
});
it("preserves 139 selected candidates across 154 rows and shows all 15 held rows", async () => {
  render(<HistoricalProjectImport navigate={vi.fn()} />);
  await screen.findByLabelText("候选 JSON 文件");
  await upload(154);
  expect(screen.getByText("共 154 条，已选 139 条")).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: "选择全部可处理候选" })).toBeChecked();
  expect(screen.queryByRole("textbox", { name: "row-0 项目编号" })).not.toBeInTheDocument();
  expect(screen.queryByText("合成项目20")).not.toBeInTheDocument();
  fireEvent.click(within(screen.getByRole("row", { name: /SYN-0 / })).getByRole("checkbox"));
  expect(screen.getByRole("checkbox", { name: "选择全部可处理候选" })).toBePartiallyChecked();
  const visited = new Set<string>();
  for (let page = 1; page <= 8; page++) {
    for (const item of screen.getAllByText(/^合成项目\d+$/)) visited.add(item.textContent ?? "");
    if (page < 8) fireEvent.click(screen.getByTitle("Next Page"));
  }
  expect(visited.size).toBe(154);
  expect(screen.getByText("共 154 条，已选 138 条")).toBeInTheDocument();
  expect(await screen.findByText("合成项目153")).toBeInTheDocument();
  expect(screen.getAllByText("需人工核对")).toHaveLength(14);
  expect(within(screen.getByRole("row", { name: /SYN-153/ })).getByRole("checkbox")).toBeDisabled();
});
it("blocks confirmation until an explicit PM is selected, and invalidates preview when selection changes", async () => {
  render(<HistoricalProjectImport navigate={vi.fn()} />);
  await screen.findByLabelText("候选 JSON 文件"); await upload(); await chooseCustomer();
  expect(screen.getByRole("button", { name: "确认导入" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "预检" }));
  expect(await screen.findByText("请选择 PM")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认导入" })).toBeDisabled();
  await assignSelected();
  fireEvent.click(screen.getByRole("button", { name: "预检" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认导入" })).toBeEnabled());
  fireEvent.click(within(screen.getByRole("row", { name: /SYN-0/ })).getByRole("checkbox"));
  expect(screen.getByRole("button", { name: "确认导入" })).toBeDisabled();
});
it("ignores a stale preview after the file changes", async () => {
  let resolvePreview: ((value: ReturnType<typeof ok>) => void) | undefined;
  post.mockImplementation(() => new Promise(resolve => { resolvePreview = resolve; }));
  render(<HistoricalProjectImport navigate={vi.fn()} />);
  await screen.findByLabelText("候选 JSON 文件"); await upload(); await chooseCustomer(); await assignSelected();
  fireEvent.click(screen.getByRole("button", { name: "预检" }));
  await upload(2);
  resolvePreview?.(ok({ rows: [{ ...candidate(0), pm_id: 42, issues: [], pm_label: "经理" }], ready_count: 1, blocked_count: 0, selected_count: 1, confirmation_token: "stale" }));
  await waitFor(() => expect(screen.getByText("合成项目1")).toBeInTheDocument());
  expect(screen.getByRole("button", { name: "确认导入" })).toBeDisabled();
});

async function readyForConfirmation() {
  render(<HistoricalProjectImport navigate={vi.fn()} />);
  await screen.findByLabelText("候选 JSON 文件"); await upload(2); await chooseCustomer(); await assignSelected();
  fireEvent.click(screen.getByRole("button", { name: "预检" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认导入" })).toBeEnabled());
}
it("invalidates preview when customer or row PM selection changes", async () => {
  await readyForConfirmation();
  fireEvent.click(screen.getByRole("button", { name: "Clear" }));
  expect(screen.getByRole("button", { name: "确认导入" })).toBeDisabled();
  await chooseCustomer();
  fireEvent.click(screen.getByRole("button", { name: "预检" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认导入" })).toBeEnabled());
  await assignSelected();
  expect(screen.getByRole("button", { name: "确认导入" })).toBeDisabled();
});
it("retries an uncertain confirmation with the same key and retains unfinished candidates", async () => {
  await readyForConfirmation();
  const attempts: unknown[] = [];
  post.mockImplementation(async (_path: string, request: { body: unknown }) => {
    attempts.push(request.body);
    if (attempts.length === 1) throw new TypeError("网络中断");
    return ok({ created_count: 2, replayed: true, items: [{ row_key: "row-0", project_id: 900, project_code: "SYN-0" }, { row_key: "row-1", project_id: 901, project_code: "SYN-1" }] });
  });
  fireEvent.click(screen.getByRole("button", { name: "确认导入" }));
  fireEvent.click(await screen.findByRole("button", { name: "导入所选项目" }));
  expect(await within(screen.getByRole("dialog")).findByText(/可重试本次确认/)).toBeInTheDocument();
  await waitFor(() => expect(within(screen.getByRole("dialog")).getByRole("button", { name: /导入所选项目/ })).toBeEnabled());
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: /导入所选项目/ }));
  expect(await screen.findByRole("link", { name: "SYN-0" })).toHaveAttribute("href", "/projects/900");
  expect(attempts).toHaveLength(2);
  expect(attempts[0]).toEqual({ confirmation_token: "signed-preview", idempotency_key: expect.any(String) });
  expect(attempts[1]).toEqual(attempts[0]);
  expect(screen.getByText("共 2 条，已选 0 条")).toBeInTheDocument();
});
it("requires a fresh preview after a confirmation conflict", async () => {
  await readyForConfirmation();
  post.mockResolvedValue({ response: new Response(null, { status: 409 }), error: { detail: "编号冲突" } });
  fireEvent.click(screen.getByRole("button", { name: "确认导入" }));
  fireEvent.click(await screen.findByRole("button", { name: "导入所选项目" }));
  expect(await screen.findByText("项目或人员资料已变化，请重新预检后确认导入。")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认导入" })).toBeDisabled();
});

it("locks the previous batch while another candidate file is still being read", async () => {
  await readyForConfirmation();
  let finishRead: ((text: string) => void) | undefined;
  const file = new File([], "delayed.json", { type: "application/json" });
  Object.defineProperty(file, "text", { value: () => new Promise<string>(resolve => { finishRead = resolve; }) });
  fireEvent.change(screen.getByLabelText("候选 JSON 文件"), { target: { files: [file] } });
  expect(screen.getByRole("status")).toHaveTextContent("delayed.json");
  expect(screen.getByRole("button", { name: "预检" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "确认导入" })).toBeDisabled();
  expect(screen.getByLabelText("候选 JSON 文件")).toBeDisabled();
  expect(screen.getByLabelText("导入客户")).toBeDisabled();
  expect(screen.getByLabelText("批量选择 PM")).toBeDisabled();
  expect(within(screen.getByRole("row", { name: /SYN-0/ })).getByRole("checkbox")).toBeDisabled();
  post.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "预检" }));
  expect(post).not.toHaveBeenCalled();
  await act(async () => { finishRead?.(JSON.stringify({ rows: [{ ...candidate(3), project_name: "新批次候选" }] })); });
  expect(await screen.findByText("新批次候选")).toBeInTheDocument();
  expect(screen.queryByText("合成项目0")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "预检" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "确认导入" })).toBeDisabled();
});

it("ignores a programmatic file event during confirmation and preserves the retry key", async () => {
  await readyForConfirmation();
  const attempts: unknown[] = [];
  let failConfirm: ((error: Error) => void) | undefined;
  post.mockImplementation((_path: string, request: { body: unknown }) => {
    attempts.push(request.body);
    return new Promise((_resolve, reject) => { failConfirm = reject; });
  });
  fireEvent.click(screen.getByRole("button", { name: "确认导入" }));
  fireEvent.click(await screen.findByRole("button", { name: "导入所选项目" }));
  const file = new File([], "interference.json", { type: "application/json" });
  let readStarted = false;
  Object.defineProperty(file, "text", { value: async () => { readStarted = true; return JSON.stringify({ rows: [{ ...candidate(9), project_name: "不得进入的批次" }] }); } });
  await act(async () => { fireEvent.change(screen.getByLabelText("候选 JSON 文件"), { target: { files: [file] } }); });
  expect(readStarted).toBe(false);
  expect(screen.queryByText("不得进入的批次")).not.toBeInTheDocument();
  expect(screen.getByText("合成项目0")).toBeInTheDocument();
  await act(async () => { failConfirm?.(new TypeError("网络结果未知")); });
  expect(await within(screen.getByRole("dialog")).findByText(/可重试本次确认/)).toBeInTheDocument();
  post.mockImplementation(async (_path: string, request: { body: unknown }) => {
    attempts.push(request.body);
    return ok({ created_count: 2, replayed: true, items: [{ row_key: "row-0", project_id: 900, project_code: "SYN-0" }, { row_key: "row-1", project_id: 901, project_code: "SYN-1" }] });
  });
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: /导入所选项目/ }));
  expect(await screen.findByRole("link", { name: "SYN-0" })).toHaveAttribute("href", "/projects/900");
  expect(attempts).toHaveLength(2);
  expect(attempts[1]).toEqual(attempts[0]);
  expect(screen.getByText("共 2 条，已选 0 条")).toBeInTheDocument();
});

it("releases the file lock after reading fails so another file can be chosen", async () => {
  render(<HistoricalProjectImport navigate={vi.fn()} />);
  await screen.findByLabelText("候选 JSON 文件");
  const file = new File([], "unreadable.json", { type: "application/json" });
  Object.defineProperty(file, "text", { value: async () => { throw new Error("文件已不可读取"); } });
  fireEvent.change(screen.getByLabelText("候选 JSON 文件"), { target: { files: [file] } });
  expect(await screen.findByText("文件已不可读取")).toBeInTheDocument();
  expect(screen.getByLabelText("候选 JSON 文件")).toBeEnabled();
  await upload(3);
  expect(await screen.findByText("合成项目2")).toBeInTheDocument();
  expect(screen.queryByText("文件已不可读取")).not.toBeInTheDocument();
});
