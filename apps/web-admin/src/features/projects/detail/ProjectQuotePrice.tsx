import { useCallback } from "react";
import { Tooltip } from "antd";
import { amountAllowed } from "../../operations/amountVisibility";
import { sourceApi } from "../../operations/sourceApi";
import { ResourceState } from "../ResourceState";
import { useResource } from "../useResource";

export function ProjectQuotePrice({ projectId, navigate }: { projectId: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => sourceApi.get(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (!amountAllowed(state.data, "value")) return <>无报价金额查看权限</>;
  const quote = state.data.approved_quote;
  if (!quote) return <>暂无已通过报价</>;
  const href = `/quotations/${projectId}`;
  return <Tooltip title="点击查看详情" mouseEnterDelay={0.5} trigger={["hover", "focus"]}>
    <a href={href} onClick={event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      navigate(href);
    }}>{quote.pricing_method || "计价方式未填写"} · {quote.unit_price == null ? "单价未填写" : quote.unit_price + " 元"}</a>
  </Tooltip>;
}
