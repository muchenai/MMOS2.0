import { useCallback, useEffect, useState } from "react";
import { Button, Select, Typography } from "antd";
import { api, type ProjectFilterKind } from "./api";
import { useResource } from "./useResource";

export type ProjectFilterOption = { value: string; label: string };
export function ProjectFilterSelect({ kind, label, value, multiple = true, selectedOptions, onChange }: {
  kind: ProjectFilterKind;
  label: string;
  value?: string[];
  multiple?: boolean;
  selectedOptions?: ProjectFilterOption[];
  onChange: (value?: string[], options?: ProjectFilterOption[]) => void;
}) {
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const [localPicked, setLocalPicked] = useState<ProjectFilterOption[]>([]);
  const picked = selectedOptions ?? localPicked;
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(typed), 250);
    return () => window.clearTimeout(timer);
  }, [typed]);
  const loader = useCallback(
    (signal: AbortSignal) => api.projectFilterOptions(kind, search, signal),
    [kind, search],
  );
  const state = useResource(loader);
  const choices = (state.data?.items ?? []).map((item) => ({ value: item.value, label: item.label }));
  for (const item of [...picked].reverse()) {
    if (value?.includes(item.value) && !choices.some((choice) => choice.value === item.value)) choices.unshift(item);
  }

  return <span className="project-filter-choice">
    <Select
      aria-label={label}
      value={multiple ? value : value?.[0]}
      placeholder={label}
      allowClear
      {...(multiple ? { mode: "multiple" as const, maxTagCount: "responsive" as const } : {})}
      showSearch={{ filterOption: false, onSearch: setTyped }}
      loading={state.loading}
      options={choices}
      onChange={(next) => {
        const values = Array.isArray(next) ? next : next ? [next] : [];
        const nextPicked = values.map((selected) => choices.find((item) => item.value === selected) ?? picked.find((item) => item.value === selected)).filter((item): item is ProjectFilterOption => Boolean(item));
        setLocalPicked(nextPicked);
        onChange(values, nextPicked);
      }}
    />
    {state.error && <Typography.Text type="danger" role="alert">选项加载失败 <Button type="link" size="small" onClick={state.reload}>重试</Button></Typography.Text>}
  </span>;
}
