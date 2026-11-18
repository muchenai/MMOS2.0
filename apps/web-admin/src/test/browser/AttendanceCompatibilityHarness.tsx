import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { LegacyAttendancePage } from "../../features/attendance/AttendancePage";
import { AttendanceSubmit } from "../../features/attendance/AttendanceSubmit";
import { attendanceApi } from "../../features/attendance/api";
import { EMPTY_CAPABILITIES } from "../../features/projects/permissions";
import type { Schema } from "../../features/projects/api";
import "@mmos/ui/styles.css";

if (!import.meta.env.DEV) throw new Error("Development fixture only");
// Synthetic fixtures intercept every attendance operation used by this page.
const values = { employee_type: "线上", wage_days: "8", attendance_days: "8", performance_amount: "0", extra_amount: null, remarks: null };
const roster: Schema["AttendanceRosterOut"] = {
  project_id: 12, project_code: "SYNTH", project_name: "历史合成项目", month: "2026-11",
  pm_name: "合成PM", pa_name: "", can_read: true, can_submit: true,
  items: [{ person_key: "person:1", person_id: 1, employee_no: "MCE000000000004", name: "合成甲", roles: ["PM"], eligible: true, reason: "", effective_values: { PM: values } }],
};
attendanceApi.capabilities = async () => ({ can_read: true, can_submit: true, can_review: false, selectable_months: ["2026-11"] });
attendanceApi.projects = async () => ({ count: 1, items: [{ project_id: 12, project_code: "SYNTH", project_name: "历史合成项目", can_read: true, can_submit: true }] });
attendanceApi.roster = async () => roster;
attendanceApi.effective = async () => ({ count: 1, items: [{ id: 1, row_id: 1, submission_id: 1, person_key: "person:1", actor_id: 1, source_snapshot: {}, employee_no: "MCE000000000004", name: "合成甲", role: "PM", values, source_kind: "ONLINE", actor_name: "合成PM", submitted_at: "2026-11-09T07:09:00Z", effective_at: "2026-11-09T07:09:00Z", can_edit: false, edit_reason: "permission_denied", version: 1 }] });
attendanceApi.history = async () => ({ count: 0, items: [] });
attendanceApi.submit = async () => { throw new Error("合成页面不保存"); };
const capabilities = { ...EMPTY_CAPABILITIES, operations: { "annotation.view_monthly_attendance": true, "annotation.submit_monthly_attendance": true } };
createRoot(document.getElementById("root")!).render(<AppProviders><main style={{ padding: 24 }}><LegacyAttendancePage path="/attendance/projects/12/month/2026-11" capabilities={capabilities} /><AttendanceSubmit roster={roster} onSaved={() => {}} onDenied={() => {}} /></main></AppProviders>);
