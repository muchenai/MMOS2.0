import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { OutputFacts } from "../../features/output/OutputFacts";
import type { OutputFact } from "../../features/output/api";
import "@mmos/ui/styles.css";

if (!import.meta.env.DEV) throw new Error("Development fixture only");
// All data is synthetic; this entry makes no business API calls.
const row: OutputFact = {
  id: 1, project_id: 12, person_key: "synthetic", can_view_person: false,
  person_view_reason: "", employee_no: "SYNTH-001", person_name: "合成人员", person_type: "内部",
  work_date: "2026-10-10", work_type: "标注", subproject_identifier: "", record_kind: "DETAIL",
  parent_record_key: "", confirmation_status: "已确认", normalized_fields: { 姓名: "合成人员", 产出量: "200", 有效产出量: "60" },
  effective_quantity: "200", source_effective_quantity: "60", effective_quantity_basis: "AWAITING_ACCEPTANCE",
  missing_columns: [], source_record_key: "r1", logical_source_id: "synthetic", updated_at: "2026-11-17T10:00:00+08:00",
};
createRoot(document.getElementById("root")!).render(<AppProviders><main style={{ padding: 24 }}><OutputFacts rows={[row]} count={1} page={1} onPage={() => {}} currentSource="synthetic" /></main></AppProviders>);
