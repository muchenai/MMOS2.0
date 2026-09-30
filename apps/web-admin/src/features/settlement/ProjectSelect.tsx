import { useCallback, useState } from "react";
import { Button, Select, Space } from "antd";
import { api } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";

export function ProjectSelect({ value, onChange }: { value?: number; onChange?: (value?: number) => void }) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => api.projects({ search, offset: (page - 1) * 20, limit: 20 }, signal), [search, page]));
  if (state.error) return <ResourceState error={state.error} reload={state.reload} />;
  return <Space.Compact><Select aria-label="项目" style={{ minWidth: 260 }} placeholder="搜索并选择项目" allowClear showSearch filterOption={false}
    loading={state.loading} value={value} onChange={onChange} onSearch={(text) => { setSearch(text); setPage(1); }}
    options={state.data?.items.map((item) => ({ value: item.project_id, label: `${item.project_code} · ${item.project_name}` }))} />
    <Button disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</Button><Button disabled={!state.data || page * 20 >= state.data.count} onClick={() => setPage(page + 1)}>下一页</Button></Space.Compact>;
}
