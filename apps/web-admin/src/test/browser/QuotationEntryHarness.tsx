/** Real quotation routes in an isolated router; Playwright intercepts every API call. */
import { createRoot } from "react-dom/client";
import { useCallback, useState } from "react";
import { Button } from "antd";
import { AppProviders } from "../../app/AppProviders";
import QuotationPage from "../../features/quotations/QuotationPage";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { useProjectListReturn } from "../../shared/navigation/pilotNavigation";

function ProjectOrigin({ navigate }: { navigate: (path: string) => void }) {
  const back = useProjectListReturn(12);
  return <><p>合成项目入口</p><Button onClick={() => navigate("/quotations/12")}>提交项目报价</Button><Button onClick={() => navigate(back)}>返回原项目列表</Button></>;
}
export function Harness() {
  const [path, setPath] = useState(new URLSearchParams(location.search).get("route") || "/quotations");
  const navigate = useCallback((next: string) => setPath(next), []);
  return <AppProviders><PilotNavigationProvider path={path}><main style={{ padding: 16 }}>
    <output aria-label="当前路由">{path}</output>
    {path.startsWith("/quotations") ? <QuotationPage path={path} navigate={navigate} />
      : path.startsWith("/projects/") ? <ProjectOrigin navigate={navigate} />
      : <Button onClick={() => navigate("/projects/12")}>打开合成项目</Button>}
  </main></PilotNavigationProvider></AppProviders>;
}
createRoot(document.getElementById("root")!).render(<Harness />);
