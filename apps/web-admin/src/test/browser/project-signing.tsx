import { createRoot } from "react-dom/client";
import { useState } from "react";
import { AppProviders } from "../../app/AppProviders";
import { ProjectSigningDetails } from "../../features/projects/detail/ProjectSigning";
import TodoPage from "../../features/todos/TodoPage";
import type { Schema } from "../../features/projects/api";
import "../../features/projects/detail/project-detail.css";

const summary: Schema["ProjectSigningSummary"] = { required: true, version: 1, can_manage: true, can_view_quotation: false, state: "PENDING", quote_id: null, quote_round: null, latest_quote_status: null, has_newer_quote: false, signing_confirmation_result: "", signing_confirmed_at: null, signing_file_id: null, signing_file_name: "", signing_file_content_type: "", aidp_project_id: "", aidp_subproject_id: "" };
export function ProjectSigningHarness() {
  const pmo = new URLSearchParams(location.search).get("role") !== "pm";
  const [path, setPath] = useState(pmo ? "/todos" : "/projects/12/signing");
  const [revision, setRevision] = useState(0);
  const [denied, setDenied] = useState(false);
  return <main style={{ padding: 24 }}>
    {denied ? <p>签单访问已撤销</p> : path === "/todos" ? <TodoPage path={path} navigate={setPath} canManageSigning={pmo} /> : <>
      <h1>客户标识与签单</h1>
      <ProjectSigningDetails projectId={12} summary={summary} canManage={pmo} navigate={setPath} onDenied={() => setDenied(true)} onChanged={() => setRevision(current => current + 1)} />
      <p>项目资料刷新 {revision} 次</p>
      <button onClick={() => setPath("/todos")}>返回待办</button>
    </>}
  </main>;
}
createRoot(document.getElementById("root")!).render(<AppProviders><ProjectSigningHarness /></AppProviders>);
