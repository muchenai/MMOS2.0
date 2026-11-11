/** Real entry components with synthetic HTTP intercepted by the browser spec. */
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import OutputPage from "../../features/output/OutputPage";
import { OutputDetail } from "../../features/output/OutputDetail";
import { ProjectDocuments } from "../../features/projects/ProjectDocuments";
import { ProjectMetrics } from "../../features/projects/ProjectMetrics";
import { TrialActions } from "../../features/projects/TrialActions";
import { useMutation } from "../../features/projects/useResource";
import { trialFixture } from "../fixtures";

export function Harness() {
  const entry = new URLSearchParams(window.location.search).get("entry");
  const mutation = useMutation();
  return <AppProviders><main style={{ padding: 16 }}>
    {entry === "documents" ? <ProjectDocuments projectId={7} projectCode="SYNTH-7" projectName="合成产出项目" focusKind="OUTPUT" onChanged={() => undefined} onDenied={() => undefined} />
      : entry === "trial" ? <TrialActions trial={{ ...trialFixture, project_id: 7, can_configure_output: true }} mutation={mutation} onChanged={() => undefined} />
      : entry === "detail" ? <OutputDetail projectId={7} canConfigure navigate={() => undefined} />
      : entry === "metrics" ? <ProjectMetrics projectId={7} navigate={() => undefined} onDocuments={() => undefined} />
      : <OutputPage />}
  </main></AppProviders>;
}
createRoot(document.getElementById("root")!).render(<Harness />);
