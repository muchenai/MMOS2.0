import { useEffect } from "react";

// Keep old bookmarks working while all quotation work lives on the detail page.
export function QuotationEntryPage({ projectId, navigate }: { projectId: number; navigate: (path: string, options?: { replace?: boolean }) => void }) {
  useEffect(() => { navigate(`/quotations/${projectId}`, { replace: true }); }, [projectId, navigate]);
  return null;
}
