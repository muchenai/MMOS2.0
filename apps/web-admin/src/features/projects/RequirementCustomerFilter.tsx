import { useCallback, useState } from "react";
import { Alert, Button, Select, Space, Spin } from "antd";
import { CloseCircleFilled } from "@ant-design/icons";
import { api } from "./api";
import { useResource } from "./useResource";

export function RequirementCustomerFilter({ value, onChange }: {
  value?: number;
  onChange: (value: number | undefined) => void;
}) {
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const loader = useCallback((signal: AbortSignal) => api.requirementCustomers({ search, offset, limit: 20 }, signal), [search, offset]);
  const state = useResource(loader, { refreshOnPermissionsChanged: true });
  const selectedLoader = useCallback((signal: AbortSignal) => value
    ? api.requirementCustomers({ customer_id: value, search: "", offset: 0, limit: 1 }, signal)
    : Promise.resolve({ count: 0, items: [] }), [value]);
  const selected = useResource(selectedLoader, { refreshOnPermissionsChanged: true });
  const choices = (state.data?.items ?? []).map(row => ({ value: row.id, label: row.label }));
  if (value && !choices.some(row => row.value === value)) {
    choices.unshift({ value, label: selected.data?.items.find(row => row.id === value)?.label ?? "已选客户" });
  }
  const error = state.error || selected.error;
  return <Space orientation="vertical" style={{ width: 240, maxWidth: "100%" }}>
    <Select id="requirement-customer-filter" aria-label="客户" style={{ width: "100%" }} value={value} placeholder="全部客户"
      allowClear={{ clearIcon: <CloseCircleFilled aria-label="清空客户" /> }}
      onChange={onChange} options={error ? [] : choices} loading={state.loading || selected.loading}
      showSearch={{ filterOption: false, onSearch: term => { setSearch(term); setOffset(0); state.reload(); } }}
      onOpenChange={open => { if (open) { setSearch(""); setOffset(0); state.reload(); } }}
      notFoundContent={error ? "加载失败" : state.loading ? <Spin size="small" /> : "暂无匹配客户"}
      popupRender={menu => <>{menu}{!error && (state.data?.count ?? 0) > 20 && <Space onMouseDown={event => event.preventDefault()} style={{ padding: 8 }}>
        <Button size="small" disabled={state.loading || !offset} onClick={() => { setOffset(offset - 20); state.reload(); }}>上一页</Button>
        <Button size="small" disabled={state.loading || offset + 20 >= (state.data?.count ?? 0)} onClick={() => { setOffset(offset + 20); state.reload(); }}>下一页</Button>
      </Space>}</>}
    />
    {error && <Alert type="error" title="加载失败" action={<Button size="small" onClick={() => { state.reload(); selected.reload(); }}>重试</Button>} />}
  </Space>;
}
