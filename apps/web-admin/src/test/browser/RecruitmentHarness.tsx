/** Isolated UI fixture; all API traffic is intercepted by Playwright. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { ProjectDetailOverview } from "../../features/projects/detail/ProjectDetailOverview";
import type { Project } from "../../features/projects/api";
import RecruitmentPage from "../../features/recruitment/RecruitmentPage";
import "../../app/styles.css";
export function Harness() {
  const [path, setPath] = useState("/recruitment-requests/4");
  if (new URLSearchParams(window.location.search).has("project")) return <AppProviders><main style={{ padding: 16, minWidth: 0 }}><ProjectDetailOverview
    project={{ project_id: 12, project_code: "P12", project_name: "招聘验收项目", project_type: "SUBPROJECT", status: "OPERATING", project_origin: "NATIVE", can_view_finance: false } as Project}
    navigate={setPath} onDenied={() => undefined} onChanged={() => undefined} onCategoryChange={() => undefined} manageAll={false}
  /></main></AppProviders>;
  return <AppProviders><main style={{ padding: 16, minWidth: 0 }}><RecruitmentPage path={path} navigate={setPath} /></main></AppProviders>;
}
createRoot(document.getElementById("root")!).render(<Harness />);
