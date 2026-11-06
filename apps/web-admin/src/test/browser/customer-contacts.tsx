import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { CustomerDetail } from "../../features/projects/CustomerDetail";
import { legacyCapabilities } from "../fixtures";
createRoot(document.getElementById("root")!).render(<AppProviders><main style={{ padding: 16 }}><CustomerDetail id={7} capabilities={{ ...legacyCapabilities, manage_customers: true }} navigate={() => undefined} /></main></AppProviders>);
