import { createRoot } from "react-dom/client";
import { useState } from "react";
import { AppProviders } from "../../app/AppProviders";
import { QuotationForm } from "../../features/quotations/QuotationForm";
import { quotationFixture } from "../quotationFixture";
import type { Schema } from "../../features/projects/api";

export function SigningHarness() {
  const [saved, setSaved] = useState(false);
  const context: Schema["QuotationContext"] = {
    flow_revision: 7, requires_signing_confirmation: new URLSearchParams(location.search).get("signing") !== "no",
    project_id: 12, commercial_workflow_version: 2, eligible: true, blocked_reason: "",
    source: quotationFixture.source, latest_quote: null, history: [], pricing_methods: ["包时", "包天", "包月", "计件"],
    capabilities: { ...quotationFixture.capabilities, can_create: true, can_review: false, can_submit_directly: true },
  };
  return <main style={{ padding: 24 }}>{saved && <p>已保存报价</p>}<QuotationForm context={context} onChanged={() => setSaved(true)} onDenied={() => {}} /></main>;
}
createRoot(document.getElementById("root")!).render(<AppProviders><SigningHarness /></AppProviders>);
