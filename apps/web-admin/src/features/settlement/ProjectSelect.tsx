import { useCallback, useState } from "react";
import { Button, Select, Space, Typography } from "antd";
import { api } from "../projects/api";
import { settlementApi } from "./api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";

export function ProjectSelect({ value, onChange, purpose = "filter", disabled = false }: { value?: number; onChange?: (value?: number) => void; purpose?: "filter" | "acceptance"; disabled?: boolean }) {
  const [selectedOption, setSelectedOption] = useState<{ value: number; label: string }>();
  const expanded = purpose === "acceptance";
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const query = { search, offset: (page - 1) * 20, limit: 20 };
    if (purpose === "acceptance") return settlementApi.acceptanceProjects(query, signal);
    const result = await api.projects(query, signal);
    return { count: result.count, items: result.items.map(item => ({ id: item.project_id, label: `${item.project_code} · ${item.project_name}` })) };
  }, [search, page, purpose]));
  if (state.error) return <ResourceState error={state.error} reload={state.reload} />;
  const selectedLabel = state.data?.items.find((item) => item.id === value)?.label
    ?? (selectedOption && selectedOption.value === value ? selectedOption.label : undefined);
  const hasMultiplePages = page > 1 || (state.data?.count ?? 0) > page * 20;
  const pagination = <Space.Compact><Button disabled={disabled || page === 1} onClick={() => setPage(page - 1)}>上一页</Button><Button disabled={disabled || !state.data || page * 20 >= state.data.count} onClick={() => setPage(page + 1)}>下一页</Button></Space.Compact>;
  const selector = <Select aria-label="项目" style={expanded ? { width: "100%", minWidth: 0 } : { minWidth: 260 }} placeholder="搜索并选择项目" allowClear showSearch filterOption={false}
    virtual={expanded ? false : undefined}
    optionRender={expanded ? (option) => <div style={{ whiteSpace: "normal", overflowWrap: "anywhere", lineHeight: 1.6, paddingBlock: 4 }}>{option.label}</div> : undefined}
    popupRender={expanded ? (menu) => <>
      {menu}
      {hasMultiplePages && (
        <div style={{ padding: "8px 4px 4px", borderTop: "1px solid var(--ant-color-border-secondary, #f0f0f0)" }} onMouseDown={e => e.preventDefault()}>
          {pagination}
        </div>
      )}
    </> : undefined}
    disabled={disabled} loading={state.loading} value={value} onChange={(nextValue, option) => {
      setSelectedOption(Array.isArray(option) ? undefined : option);
      onChange?.(nextValue);
    }} onSearch={(text) => { setSearch(text); setPage(1); }}
    options={state.data?.items.map((item) => ({ value: item.id, label: item.label }))} />;
  return expanded ? <div style={{ width: "100%", minWidth: 0 }}>
    {selector}
    {selectedLabel && <Typography.Paragraph aria-label="已选项目完整信息" style={{ margin: "12px 0", whiteSpace: "normal", overflowWrap: "anywhere" }}>已选项目：{selectedLabel}</Typography.Paragraph>}
  </div> : <Space.Compact className="finance-project-filter">{selector}{hasMultiplePages && pagination}</Space.Compact>;
}
