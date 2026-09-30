import { useCallback, useEffect, useState } from "react";
import { Button, Select, Space } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { ApiError } from "../projects/api";
import { settlementApi } from "./api";
export function SourceSelect({ projectId, receipt, value, onChange, onDenied }: { onDenied?: (error: Error) => void; projectId: number; receipt: boolean; value?: number; onChange?: (value: number) => void }) {
  const [page, setPage] = useState(1); const [search, setSearch] = useState("");
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const query = { project_id: projectId, search, offset: (page - 1) * 20, limit: 20 };
    if (receipt) { const data = await settlementApi.receivables({ ...query, outstanding_only: true }, signal); return { count: data.count, options: data.items.map((row) => ({ value: row.id, label: `${row.invoice_no} · ${row.batch_title} · 待收 CNY ${row.outstanding_amount} · 到期 ${row.due_date}` })) }; }
    const data = await settlementApi.acceptances(query, signal); return { count: data.count, options: data.items.filter((row) => row.status !== "VOIDED").map((row) => ({ value: row.acceptance_id, label: `第 ${row.sequence} 批 · ${row.title} · CNY ${row.amount}` })) };
  }, [projectId, receipt, search, page]));
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error); }, [state.error, onDenied]);
  if (state.error) return <ResourceState error={state.error} reload={state.reload} />;
  return <><Select aria-label={receipt ? "应收款" : "验收批次"} style={{ width: "100%" }} showSearch filterOption={false} loading={state.loading} value={value} onChange={onChange} onSearch={(v) => { setSearch(v); setPage(1); }} options={state.data?.options} /><Space><Button size="small" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页候选</Button><Button size="small" disabled={!state.data || page * 20 >= state.data.count} onClick={() => setPage(page + 1)}>下一页候选</Button></Space></>;
}
