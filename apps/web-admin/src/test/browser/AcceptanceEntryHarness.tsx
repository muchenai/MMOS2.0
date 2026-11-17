/** Isolated real-component fixture; all HTTP is intercepted by Playwright. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { Button, Space } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectDetail } from "../../features/projects/ProjectDetail";
import { AcceptancePage } from "../../features/settlement/AcceptancePage";
import { ProjectAcceptances } from "../../features/settlement/ProjectAcceptances";
import { EMPTY_CAPABILITIES } from "../../features/projects/permissions";
import { projectFixture } from "../fixtures";
const capabilities = { ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.create_acceptance": true, "annotation.submit_acceptance": true, "annotation.view_acceptance": true, "annotation.view_settlement_summary": true } };
const project = { ...projectFixture, project_id: 7, project_code: "SYNTH-V1", project_name: "旧项目完整验收验证", commercial_workflow_version: 1, can_view_settlement_summary: true, customer_name: "合成客户", pm_name: "合成PM" };
export function Harness() {
  const [entry, setEntry] = useState("detail");
  return <AppProviders><main style={{ padding: 16 }}><Space wrap style={{ marginBottom: 16 }}>{[["detail", "项目详情入口"], ["section", "项目内验收入口"], ["management", "验收管理入口"]].map(([key, name]) => <Button key={key} onClick={() => setEntry(key)}>{name}</Button>)}</Space>
    {entry === "detail" ? <ProjectDetail id={7} manageAll={false} capabilities={capabilities} navigate={() => undefined} />
      : entry === "section" ? <ProjectAcceptances projectId={7} workflowVersion={1} projectSource={project} capabilities={capabilities} canView={false} canCreate navigate={() => undefined} onChanged={() => undefined} />
      : <AcceptancePage capabilities={capabilities} canView={false} canCreate navigate={() => undefined} />}
  </main></AppProviders>;
}
createRoot(document.getElementById("root")!).render(<Harness />);
