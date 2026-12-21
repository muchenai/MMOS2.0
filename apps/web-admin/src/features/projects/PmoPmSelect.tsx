import { useCallback, useState } from "react";
import { Alert, Button, Pagination, Select, Space } from "antd";
import { api } from "./api";
import { useResource } from "./useResource";

export function PmoPmSelect({ value, onChange, id, initialLabel, disabled, applicationId }: {
  applicationId?: number;
  value?: number; onChange?: (value: number | undefined) => void; id?: string; initialLabel?: string; disabled?: boolean;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<{ id: number; label: string }>();
  const state = useResource(useCallback((signal: AbortSignal) => api.pmoPmOptions({ search, offset: (page - 1) * 20, limit: 20, application_id: applicationId }, signal), [search, page, applicationId]), { refreshOnPermissionsChanged: true });
  const choices = (state.data?.items ?? []).map(row => ({ value: row.id, label: row.label }));
  if (value && !choices.some(row => row.value === value)) choices.unshift({ value, label: selected?.id === value ? selected.label : initialLabel || "已选 PM" });
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <Select id={id} aria-label="项目 PM" style={{ width: "100%" }} value={value} disabled={disabled || !!state.error} options={choices} loading={state.loading} placeholder="搜索并选择 PM" showSearch={{ filterOption: false, onSearch: term => { setSearch(term); setPage(1); state.reload(); } }} onChange={next => { const choice = choices.find(row => row.value === next); setSelected(choice ? { id: choice.value, label: choice.label } : undefined); onChange?.(next); }} />
    {!!state.data && state.data.count > 20 && <Pagination simple size="small" current={page} pageSize={20} total={state.data.count} showSizeChanger={false} disabled={disabled} onChange={next => { setPage(next); state.reload(); }} />}
    {state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试 PM 选项</Button>} />}
  </Space>;
}
