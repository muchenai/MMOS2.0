import { useCallback, useEffect, useState } from "react";
import { Button, Select, Typography } from "antd";
import { api, type ProjectFilterKind } from "./api";
import { useResource } from "./useResource";

export type FilterOption = { value: string; label: string };

export function ProjectFilterSelect({ kind, label, value, onChange }: {
  kind: ProjectFilterKind;
  label: string;
  value?: string;
  onChange: (value?: string) => void;
}) {
  const { state, setTyped } = useFilterChoices(kind);
  const [picked, setPicked] = useState<FilterOption>();
  const choices = (state.data?.items ?? []).map((item) => ({ value: item.value, label: item.label }));
  if (value && picked?.value === value && !choices.some((item) => item.value === value))
    choices.unshift(picked);

  return <span className="project-filter-choice">
    <Select
      aria-label={label}
      value={value}
      placeholder={label}
      allowClear
      showSearch={{ filterOption: false, onSearch: setTyped }}
      loading={state.loading}
      options={choices}
      onChange={(next) => {
        setPicked(choices.find((item) => item.value === next));
        onChange(next);
      }}
    />
    {state.error && <Typography.Text type="danger" role="alert">选项加载失败 <Button type="link" size="small" onClick={state.reload}>重试</Button></Typography.Text>}
  </span>;
}

function useFilterChoices(kind: ProjectFilterKind) {
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(typed), 250);
    return () => window.clearTimeout(timer);
  }, [typed]);
  const loader = useCallback(
    (signal: AbortSignal) => api.projectFilterOptions(kind, search, signal),
    [kind, search],
  );
  const state = useResource(loader);
  return { state, setTyped };
}

export function ProjectMultiFilterSelect({ kind, label, value = [], onChange }: {
  kind: ProjectFilterKind;
  label: string;
  value?: FilterOption[];
  onChange: (values: FilterOption[]) => void;
}) {
  const { state, setTyped } = useFilterChoices(kind);
  return <span className="project-filter-choice">
    <Select<FilterOption[]> mode="multiple" labelInValue maxTagCount="responsive" allowClear
      aria-label={label} placeholder={label} value={value} loading={state.loading}
      showSearch={{ filterOption: false, onSearch: setTyped }}
      options={state.data?.items ?? []}
      onChange={next => { onChange(next); setTyped(""); }}
    />
    {state.error && <Typography.Text type="danger" role="alert">选项加载失败 <Button type="link" size="small" onClick={state.reload}>重试</Button></Typography.Text>}
  </span>;
}
