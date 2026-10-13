import { useCallback, useEffect } from "react";
import { Alert, Typography } from "antd";
import { CommercialDetail } from "@mmos/ui";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { refreshTodos } from "../todos/api";
import { quotationApi, type Quote } from "./api";
import { QuotationForm } from "./QuotationForm";

export function QuotationEntryPage({ projectId, navigate }: { projectId: number; navigate: (path: string, options?: { replace?: boolean }) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => quotationApi.context(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  const context = state.data;
  const status = context?.latest_quote?.status;
  const canWrite = context && (context.capabilities.can_create || context.capabilities.can_edit || context.capabilities.can_requote);
  useEffect(() => {
    if (status === "SUCCEEDED") navigate(`/projects/${projectId}`, { replace: true });
    else if (status === "SUBMITTED" || status && !canWrite) navigate(`/quotations/${projectId}`, { replace: true });
  }, [status, canWrite, projectId, navigate]);
  const changed = (quote: Quote) => {
    refreshTodos();
    if (quote.status === "SUCCEEDED") navigate(`/projects/${projectId}`, { replace: true });
    else if (quote.status === "SUBMITTED") navigate(`/quotations/${projectId}`, { replace: true });
    else state.reload();
  };
  return <div className="quotation-entry-page"><CommercialDetail title="项目报价" onBack={() => navigate("/quotations")}>
    {!context ? <ResourceState error={state.error} reload={state.reload} /> :
      status === "SUCCEEDED" || status === "SUBMITTED" ? null : <>
        <Typography.Title level={4} className="quotation-entry-project">{context.source.project_name}</Typography.Title>
        {canWrite ? <QuotationForm key={`${context.latest_quote?.quote_id ?? "new"}-${context.latest_quote?.version ?? 0}`} context={context} onChanged={changed} onDenied={state.deny} />
          : <Alert type="info" showIcon title={context.blocked_reason || "当前无权填写项目报价，请返回报价列表查看。"} />}
      </>}
  </CommercialDetail></div>;
}
