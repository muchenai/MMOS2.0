import { useCallback, useState } from "react";
import { Alert, Button, Select, Space } from "antd";
import { useResource } from "../projects/useResource";
import { permissionApi, type State } from "./api";

export function PersonSelect({ label, value, onChange, multiple = false, known }: { label: string; value?: number | number[] | null; onChange: (value: number | number[]) => void; multiple?: boolean; known: State["people"] }) {
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [seen, setSeen] = useState<State["people"]>([]);
  const loader = useCallback(async (signal: AbortSignal) => {
    const rows = await permissionApi.people(search, offset, signal);
    if (!signal.aborted) setSeen(previous => [...new Map([...previous, ...rows].map(row => [row.id, row])).values()]);
    return rows;
  }, [search, offset]);
  const state = useResource(loader);
  const selected = Array.isArray(value) ? value : value ? [value] : [];
  const rows = state.data ?? [];
  const choices = [...rows];
  for (const id of selected) if (!choices.some((row) => row.id === id)) choices.push(seen.find((row) => row.id === id) ?? known.find((row) => row.id === id) ?? { id, name: "姓名未维护", status: "UNKNOWN" });
  return <Space orientation="vertical" style={{ width: "100%", minWidth: 200 }}>
    <Select aria-label={label} placeholder="按姓名或工号搜索" style={{ width: "100%" }} mode={multiple ? "multiple" : undefined} value={value} onChange={onChange} loading={state.loading} showSearch={{ filterOption: false, onSearch: (term) => { setSearch(term); setOffset(0); } }} options={choices.map((row) => ({ value: row.id, label: `${row.name} ${row.employee_no ?? ""}` }))} />
    {state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />}
    <Space><Button size="small" disabled={!offset || state.loading} onClick={() => setOffset((n) => Math.max(0, n - 50))}>上一页人员</Button><Button size="small" disabled={rows.length < 50 || state.loading} onClick={() => setOffset((n) => n + 50)}>下一页人员</Button></Space>
  </Space>;
}
