import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { ProjectMetrics } from "../../features/projects/ProjectMetrics";
createRoot(document.getElementById("root")!).render(<AppProviders><main style={{ padding: 24 }}><ProjectMetrics projectId={7} navigate={() => {}} onDocuments={() => {}} /></main></AppProviders>);
