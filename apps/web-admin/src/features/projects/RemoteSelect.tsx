import { useCallback, useState } from "react";
import { Alert, Button, Select, Space } from "antd";
import { options, type OptionKind } from "./api";
import { useResource } from "./useResource";

export function RemoteSelect({
  kind,
  value,
  onChange,
  id,
  initialLabel,
  disabled,
  excludeId,
  loadOptions,
  paginated = false,
}: {
  kind: OptionKind;
  value?: number;
  onChange?: (value: number | undefined) => void;
  id?: string;
  initialLabel?: string;
  disabled?: boolean;
  excludeId?: number;
  loadOptions?: typeof options;
  paginated?: boolean;
}) {
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [selectedLabel, setSelectedLabel] = useState<{ id: number; label: string; sourceLabel?: string }>();
  const sourceLabel = paginated ? initialLabel : undefined;
  const loader = useCallback(
    async (signal: AbortSignal) => ({
      ...await (loadOptions ?? options)(kind, { search, offset: paginated ? offset : 0, limit: 20 }, signal),
      sourceLabel,
    }),
    [kind, search, loadOptions, paginated, offset, sourceLabel],
  );
  const state = useResource(loader);
  // An authoritative parent rename invalidates both the old page and its cached label.
  const rows = state.data?.sourceLabel === sourceLabel ? state.data?.items ?? [] : [];
  const selectedRow = rows.find((row) => row.id === value);
  if (selectedRow && (selectedLabel?.id !== selectedRow.id || selectedLabel.label !== selectedRow.label || selectedLabel.sourceLabel !== sourceLabel))
    setSelectedLabel({ ...selectedRow, sourceLabel });
  const choices = rows.filter((row) => row.id !== excludeId).map((row) => ({ value: row.id, label: row.label }));
  if (value && value !== excludeId && !choices.some((row) => row.value === value))
    choices.unshift({ value, label: (selectedLabel?.id === value && selectedLabel.sourceLabel === sourceLabel ? selectedLabel.label : undefined) ?? initialLabel
      ?? (["people", "hrPeople", "linkPeople", "users"].includes(kind) ? "姓名未维护" : `已选 #${value}`) });
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Select
        id={id}
        value={value === excludeId ? undefined : value}
        onChange={(next) => {
          if (excludeId !== undefined && next === excludeId) return;
          const choice = choices.find((row) => row.value === next);
          setSelectedLabel(choice ? { id: choice.value, label: choice.label, sourceLabel } : undefined);
          onChange?.(next);
        }}
        disabled={disabled}
        style={{ width: "100%" }}
        allowClear
        showSearch={{
          filterOption: false,
          onSearch: (term) => {
            setSearch(term);
            setOffset(0);
            state.reload();
          },
        }}
        loading={state.loading}
        options={choices}
        popupRender={paginated ? (menu) => <>
          {menu}
          <div onMouseDown={(event) => event.preventDefault()} style={{ padding: "8px 4px", borderTop: "1px solid #f0f0f0" }}>
            <Space wrap aria-label="选项分页">
              <Button size="small" aria-label="上一页选项" disabled={disabled || state.loading || offset === 0} onClick={() => { setOffset(Math.max(0, offset - 20)); state.reload(); }}>上一页</Button>
              <span>共 {state.data?.count ?? 0} 项 · 第 {Math.floor(offset / 20) + 1} 页</span>
              <Button size="small" aria-label="下一页选项" disabled={disabled || state.loading || offset + 20 >= (state.data?.count ?? 0)} onClick={() => { setOffset(offset + 20); state.reload(); }}>下一页</Button>
            </Space>
          </div>
        </> : undefined}
        placeholder="搜索并选择"
      />
      {state.error && (
        <Alert
          type="error"
          title={state.error.message}
          action={<Button onClick={state.reload}>重试选项</Button>}
        />
      )}
    </Space>
  );
}
