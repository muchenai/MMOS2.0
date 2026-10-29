import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { ProjectDocuments } from "../../features/projects/ProjectDocuments";
import "../../features/projects/detail/project-detail.css";

createRoot(document.getElementById("root")!).render(<AppProviders><main style={{ padding: 24 }}><ProjectDocuments projectId={7} onChanged={() => {}} onDenied={() => {}} /></main></AppProviders>);
