import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { CashRecords } from "../../features/operations/CashRecords";
import { OperationDiagnosis } from "../../features/permissions/OperationDiagnosis";
import { TrialDetail } from "../../features/projects/TrialsPage";
const mode = new URLSearchParams(location.search).get("mode");
createRoot(document.getElementById("root")!).render(<AppProviders><main style={{padding:24}}>{mode === "diag" ? <OperationDiagnosis knownPeople={[{id:1,name:"测试人员",status:"ACTIVE"}]} /> : mode === "trial" ? <TrialDetail id={8} navigate={() => undefined} /> : <CashRecords query={{}} canManage={false} />}</main></AppProviders>);
