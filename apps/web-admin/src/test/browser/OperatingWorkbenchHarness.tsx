/** Browser-test entry only. Production routes never import this harness. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import OperationsWorkbench from "../../features/operations/OperationsWorkbench";

export function BrowserHarness() {
  const [path, setPath] = useState(() => new URLSearchParams(window.location.search).get("path") || "/");
  return <AppProviders><main style={{ margin: 0, padding: 16, minWidth: 0, background: "#f4f8fe", minHeight: "100vh" }}><OperationsWorkbench path={path} navigate={(url) => { window.history.pushState(null, "", url); setPath(new URL(url, window.location.origin).pathname); }} /></main></AppProviders>;
}

createRoot(document.getElementById("root")!).render(<BrowserHarness />);
