import type { Capabilities } from "../projects/api";
import { hasBusinessAccess } from "../projects/permissions";

export function outputAttendanceAccess(capabilities: Capabilities) {
  return {
    output: [
      "annotation.view_project_output_configuration",
      "annotation.manage_project_output_configuration",
      "annotation.view_project_output",
      "annotation.sync_project_output",
    ].some((code) => hasBusinessAccess(capabilities, code)),
    attendance: [
      "annotation.view_monthly_attendance",
      "annotation.submit_monthly_attendance",
      "annotation.manage_attendance_scope",
      "annotation.view_attendance_month_summary",
      "annotation.reconcile_attendance_duplicates",
    ].some((code) => hasBusinessAccess(capabilities, code)),
  };
}
