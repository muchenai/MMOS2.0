import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Select, Space } from "antd";
import { PersonAvatar } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { permissionApi, type State } from "./api";

const SEARCH_DEBOUNCE_MS = 250;

type PersonQuery = { active: boolean; search: string; offset: number };

export const PersonSelect = memo(function PersonSelect({ label, value, onChange, multiple = false, compact = false, known }: { label: string; value?: number | number[] | null; onChange: (value: number | number[] | undefined) => void; multiple?: boolean; compact?: boolean; known: State["people"] }) {
  const [query, setQuery] = useState<PersonQuery>({ active: false, search: "", offset: 0 });
  const [seen, setSeen] = useState<State["people"]>([]);
  const searchTimer = useRef<number | undefined>(undefined);
  const hasLoaded = useRef(false);
  useEffect(() => () => window.clearTimeout(searchTimer.current), []);

  const handleSearch = useCallback((term: string) => {
    window.clearTimeout(searchTimer.current);
    searchTimer.current = undefined;
    if (term === "") {
      if (hasLoaded.current) {
        setQuery({ active: true, search: "", offset: 0 });
      }
      return;
    }
    // If typing opens the dropdown in the same tick before any load happened,
    // wait for the debounce timer so typing doesn't trigger an unsearched fetch first.
    if (!hasLoaded.current) {
      setQuery((prev) => (prev.active ? { ...prev, active: false } : prev));
    }
    searchTimer.current = window.setTimeout(() => {
      searchTimer.current = undefined;
      setQuery({ active: true, search: term, offset: 0 });
    }, SEARCH_DEBOUNCE_MS);
  }, []);

  const loader = useCallback(async (signal: AbortSignal) => {
    if (!query.active) return null;
    hasLoaded.current = true;
    const rows = await permissionApi.people(query.search, query.offset, signal);
    if (!signal.aborted) setSeen(previous => [...new Map([...previous, ...rows].map(row => [row.id, row])).values()]);
    return rows;
  }, [query.active, query.search, query.offset]);

  const state = useResource(loader, { preserveDataOnReload: true });
  const options = useMemo(() => {
    const rows = state.data ?? (query.search === "" && query.offset === 0 ? known : []);
    const selected = Array.isArray(value) ? value : value ? [value] : [];
    const seenById = new Map(seen.map((row) => [row.id, row]));
    const knownById = new Map(known.map((row) => [row.id, row]));
    const present = new Set(rows.map((row) => row.id));
    const choices = [...rows];
    for (const id of selected) {
      if (!present.has(id)) {
        present.add(id);
        choices.push(seenById.get(id) ?? knownById.get(id) ?? { id, name: "姓名未维护", status: "UNKNOWN" });
      }
    }
    return choices.map(row => ({ value: row.id, label: `${row.name} ${row.employee_no ?? ""}`.trim(), person: row }));
  }, [known, query.offset, query.search, seen, state.data, value]);

  const hasMore = state.data ? state.data.length >= 50 : known.length >= 50;
  const pager = <Space>
    <Button size="small" disabled={!query.offset || state.loading} onClick={() => setQuery((prev) => ({ ...prev, active: true, offset: Math.max(0, prev.offset - 50) }))}>上一页人员</Button>
    <Button size="small" disabled={!hasMore || state.loading} onClick={() => setQuery((prev) => ({ ...prev, active: true, offset: prev.offset + 50 }))}>下一页人员</Button>
  </Space>;
  return <Space orientation="vertical" style={{ width: "100%", minWidth: compact ? 0 : 200 }}>
    <Select
      popupRender={compact ? menu => <>{menu}{(query.offset > 0 || hasMore) &&
        <div className="permission-option-pages" onMouseDown={e => e.preventDefault()}>{pager}</div>}</> : undefined}
      aria-label={label}
      placeholder="按姓名或工号搜索"
      allowClear
      style={{ width: "100%" }}
      mode={multiple ? "multiple" : undefined}
      value={value ?? undefined}
      onChange={onChange}
      onOpenChange={(open) => {
        if (open && searchTimer.current === undefined) {
          setQuery((prev) => (prev.active ? prev : { ...prev, active: true }));
        }
      }}
      loading={query.active && state.loading}
      showSearch={{ filterOption: false, onSearch: handleSearch }}
      options={options}
      optionRender={({ data }) => (
        <>
          <PersonAvatar name={data.person.name} src={data.person.avatar_url} size={24} />
          <span>{data.label}</span>
        </>
      )}
    />
    {state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />}
    {!compact && pager}
  </Space>;
});
