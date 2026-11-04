import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { CustomerDetail } from "../../features/projects/CustomerDetail";
createRoot(document.getElementById("root")!).render(<AppProviders><main style={{ padding: 16 }}><CustomerDetail id={7} navigate={() => undefined} /></main></AppProviders>);
