import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthChangeDetail } from "./MonthChangeDetail";
const api = vi.hoisted(() => ({ change: vi.fn(), confirm: vi.fn() }));
vi.mock("./api", () => ({ monthApi: api }));
const row = { id: 4, ordinal: 1, action: "UPSERT", name: "员工", employee_no: "E1", target_name: "项目", target_kind: "PROJECT", errors: [], values: {} };
const base = { id: 1, version: 1, kind: "ONLINE", status: "PREVIEW", owner_pm_name: "PM", month: "2026-11", actor_name: "PM", submitted_at: null, rows: [row], missing_records: [], error_count: 0, valid_count: 1, can_confirm: true, preview_token: "a" };
beforeEach(() => { vi.clearAllMocks(); api.change.mockResolvedValue(base); api.confirm.mockResolvedValue({}); });
function show() { render(<AppProviders><MonthChangeDetail id={1} writable navigate={() => {}} /></AppProviders>); }
it("blocks invalid full replacement without offering row exclusion", async () => {
 api.change.mockResolvedValue({ ...base, error_count: 1 }); show();
 expect(await screen.findByRole("button", { name: "确认覆盖" })).toBeDisabled();
 expect(screen.queryByRole("checkbox", { name: "保留异常行记录，仅提交有效变更" })).not.toBeInTheDocument();
});
it("blocks empty replacement", async () => {
 api.change.mockResolvedValue({ ...base, rows: [], valid_count: 0 }); show();
 expect(await screen.findByRole("button", { name: "确认覆盖" })).toBeDisabled();
});
it("automatically includes every missing row after overwrite confirmation", async () => {
 api.change.mockResolvedValue({ ...base, missing_records: [{ id: 9, version: 2, name: "旧员工", target_name: "旧项目" }] }); show();
 fireEvent.click(await screen.findByRole("button", { name: "确认覆盖" }));
 expect(await screen.findByText("覆盖本月完整出勤表？")).toBeInTheDocument();
 expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
 const buttons = screen.getAllByRole("button", { name: "确认覆盖", hidden: true }); fireEvent.click(buttons[buttons.length - 1]);
 await waitFor(() => expect(api.confirm).toHaveBeenCalledWith(1, expect.objectContaining({ remove_effective_rows: [{ id: 9, version: 2 }], exclude_errors: false })));
});
it("keeps single row edits as partial changes", async () => {
 api.change.mockResolvedValue({ ...base, kind: "ROW_EDIT" }); show();
 expect(await screen.findByRole("button", { name: "确认本次变更" })).toBeVisible();
 expect(screen.queryByRole("button", { name: "确认覆盖" })).not.toBeInTheDocument();
});
