/** Browser-only fixture. No production route imports this entry. */
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { CompanyCalendarEditor } from "../../features/operations/CompanyCalendarEditor";
import "../../features/operations/cash.css";

createRoot(document.getElementById("root")!).render(<AppProviders><main style={{ margin: 0, padding: 16, minWidth: 0 }}><CompanyCalendarEditor companies={[{ id: 1, label: "浏览器合成公司" }]} /></main></AppProviders>);
