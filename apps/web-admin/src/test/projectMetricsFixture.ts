import type { Schema } from "../features/projects/api";
export const projectMetricsFixture: Schema["ProjectMetricsOut"] = {
  project_id: 7, month: "2026-10", date_from: "2026-10-01", date_to: "2026-10-31",
  output: { quantity_basis: "OUTPUT", data_issue_count: 0, data_issue_summary: [], metrics: {
    internal_output: { value: "0", reason: "", partial: false }, external_output: { value: "10", reason: "", partial: false }, total_output: { value: "10", reason: "", partial: false },
    efficiency: { value: null, reason: "MISSING_FIELD", partial: false }, internal_hours: { value: "0", reason: "", partial: false }, external_hours: { value: null, reason: "MISSING_FIELD", partial: false },
  }, warnings: [], unknown_type_rows: 0, unknown_type_people: 0, basis: "DETAIL_ONLY", detail_count: 1, summary_count: 0, source_status: "CONFIGURED", logical_source_id: "source-1", confirmation_statuses: ["已确认", "待确认"], last_sync_status: "SUCCEEDED", last_sync_at: "2026-10-26T01:00:00Z", last_success_at: "2026-10-26T01:00:00Z", error_count: 0, coverage_from: "2026-10-01", coverage_to: "2026-10-20", can_sync: true, active_job: false },
  attendance: { people_count: 1, row_count: 1, total_days: { value: "10", reason: "", partial: false }, latest_effective_at: "2026-10-26T01:00:00Z" },
};
