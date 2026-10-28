/** Browser-test entry only. Production routes never import this harness. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import OperationsWorkbench from "../../features/operations/OperationsWorkbench";

export function BrowserHarness() {
  const [path, setPath] = useState(() => new URLSearchParams(window.location.search).get("path") || "/");
  return <AppProviders><div className="erp-shell ant-layout"><div className="erp-atmosphere" aria-hidden="true" /><div className="erp-main ant-layout"><main className="erp-content" style={{ margin: 0, padding: 16, minWidth: 0, minHeight: "100vh" }}><OperationsWorkbench path={path} navigate={(url) => { window.history.pushState(null, "", url); setPath(new URL(url, window.location.origin).pathname); }} /></main></div></div></AppProviders>;
}

createRoot(document.getElementById("root")!).render(<BrowserHarness />);
