/** Isolated UI fixture; all API traffic is intercepted by Playwright. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import RecruitmentPage from "../../features/recruitment/RecruitmentPage";
export function Harness() {
  const [path, setPath] = useState("/recruitment-requests/4");
  return <AppProviders><main style={{ padding: 16, minWidth: 0 }}><RecruitmentPage path={path} navigate={setPath} /></main></AppProviders>;
}
createRoot(document.getElementById("root")!).render(<Harness />);
