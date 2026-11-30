import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { ProjectMetrics } from "../../features/projects/ProjectMetrics";
createRoot(document.getElementById("root")!).render(<AppProviders><main style={{ padding: 24 }}><ProjectMetrics view={new URLSearchParams(location.search).get("view") === "attendance" ? "attendance" : "output"} projectId={7} navigate={() => {}} /></main></AppProviders>);
