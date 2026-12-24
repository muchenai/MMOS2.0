import { Tooltip } from "antd";
import type { Project } from "../api";
import { formatUnitPrice } from "../../../shared/presentation/formatUnitPrice";

export function ProjectQuotePrice({ projectId, quote, navigate }: {
  projectId: number; quote: Project["quotation_summary"]; navigate: (path: string) => void;
}) {
  if (!quote) return <>—</>;
  if (quote.quote_id == null) return <>暂无已通过报价</>;
  const href = `/quotations/${projectId}`;
  return <Tooltip title="点击查看详情" mouseEnterDelay={0.5} trigger={["hover", "focus"]}>
    <a href={href} onClick={event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      navigate(href);
    }}>{quote.pricing_method || "计价方式未填写"} · {quote.unit_price == null ? "单价未填写" : formatUnitPrice(quote.unit_price) + " 元"}</a>
  </Tooltip>;
}
