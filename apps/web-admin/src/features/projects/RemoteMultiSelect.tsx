import { useCallback, useState } from "react";
import { Alert, Button, Select, Space } from "antd";
import { options, type Schema } from "./api";
import { useResource } from "./useResource";

type Props = {
  id?: string;
  value?: number[];
  onChange?: (value: number[]) => void;
  initialPeople?: Schema["ProjectRolePerson"][];
  disabled?: boolean;
  loadOptions?: typeof options;
};

export function RemoteMultiSelect({ id, value = [], onChange, initialPeople = [], loadOptions = options, disabled }: Props) {
  const [search, setSearch] = useState("");
  const [selectedLabels, setSelectedLabels] = useState<Map<number, string>>(new Map());
  const loader = useCallback((signal: AbortSignal) => loadOptions("people", { search, offset: 0, limit: 20 }, signal), [loadOptions, search]);
  const state = useResource(loader);
  const savedLabels = new Map(initialPeople.map(person => [person.id, `${person.name || "姓名未维护"} · ${person.employee_no}${person.employment_status === "LEFT" ? "（已离职）" : person.employment_status === "LEAVING" ? "（待离职）" : person.status && person.status !== "ACTIVE" ? "（已停用）" : ""}`]));
  const choices = new Map((state.data?.items ?? []).map(row => [row.id, { value: row.id, label: savedLabels.get(row.id) ?? row.label }]));
  for (const personId of value) {
    if (!choices.has(personId)) choices.set(personId, { value: personId, label: savedLabels.get(personId) ?? selectedLabels.get(personId) ?? "姓名未维护" });
  }
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <Select<number[]> id={id} mode="multiple" value={[...new Set(value)]} disabled={disabled} style={{ width: "100%" }} allowClear
      showSearch={{ filterOption: false, onSearch: setSearch }} loading={state.loading} options={[...choices.values()]}
      placeholder="搜索姓名或工号，可选择多人" notFoundContent={state.loading ? "正在搜索…" : "未找到人员，请尝试姓名或工号"}
      onChange={next => {
        const unique = [...new Set(next)];
        setSelectedLabels(previous => new Map([...previous, ...unique.map(personId => [personId, choices.get(personId)?.label ?? previous.get(personId) ?? "姓名未维护"] as const)]));
        onChange?.(unique);
      }} />
    {state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试选项</Button>} />}
  </Space>;
}
