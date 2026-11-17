import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { AttendanceBatchDetail } from "../../features/attendance/AttendanceBatchDetail";
import "@mmos/ui/styles.css";
// Synthetic browser fixture only; never connects to business services.
import { attendanceApi } from "../../features/attendance/api";
import { batch, row } from "./attendancePreviewFixture";
if (new URLSearchParams(window.location.search).has("demo")) {
let reread = false;
attendanceApi.batch = async (id) => ({ ...batch, id });
attendanceApi.batchRows = async () => ({ count: 1, items: [{ ...row, can_read: true, values: { wage_days: reread ? "19" : "20" } }] });
attendanceApi.previewBatch = async () => { reread = true; return { ...batch, id: 9 }; };
}
createRoot(document.getElementById("root")!).render(<AppProviders><AttendanceBatchDetail id={3} navigate={() => undefined} onConfirmed={() => undefined} onDenied={() => undefined} /></AppProviders>);
