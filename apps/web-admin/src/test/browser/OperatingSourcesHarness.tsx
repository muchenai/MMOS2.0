/** Browser-only fixture; production routes never import this entry. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { ProjectPricingSettings } from "../../features/operations/ProjectPricingSettings";

export function Harness() {
  const [path, setPath] = useState("");
  return <AppProviders><main style={{ margin: 0, padding: 16, minWidth: 0 }}><ProjectPricingSettings projectId={3} navigate={setPath} canViewQuote /><output aria-label="跳转目标">{path}</output></main></AppProviders>;
}
createRoot(document.getElementById("root")!).render(<Harness />);
