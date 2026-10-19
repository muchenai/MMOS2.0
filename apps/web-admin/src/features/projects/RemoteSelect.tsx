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
}: {
  kind: OptionKind;
  value?: number;
  onChange?: (value: number | undefined) => void;
  id?: string;
  initialLabel?: string;
  disabled?: boolean;
  excludeId?: number;
  loadOptions?: typeof options;
}) {
  const [search, setSearch] = useState("");
  const [selectedLabel, setSelectedLabel] = useState<{ id: number; label: string }>();
  const loader = useCallback(
    (signal: AbortSignal) =>
      (loadOptions ?? options)(kind, { search, offset: 0, limit: 20 }, signal),
    [kind, search, loadOptions],
  );
  const state = useResource(loader);
  const rows = state.data?.items ?? [];
  const choices = rows.filter((row) => row.id !== excludeId).map((row) => ({ value: row.id, label: row.label }));
  if (value && value !== excludeId && !choices.some((row) => row.value === value))
    choices.unshift({ value, label: (selectedLabel?.id === value ? selectedLabel.label : undefined) ?? initialLabel
      ?? (["people", "hrPeople", "linkPeople", "users"].includes(kind) ? "姓名未维护" : `已选 #${value}`) });
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Select
        id={id}
        value={value === excludeId ? undefined : value}
        onChange={(next) => {
          if (excludeId !== undefined && next === excludeId) return;
          const choice = choices.find((row) => row.value === next);
          setSelectedLabel(choice ? { id: choice.value, label: choice.label } : undefined);
          onChange?.(next);
        }}
        disabled={disabled}
        style={{ width: "100%" }}
        allowClear
        showSearch={{
          filterOption: false,
          onSearch: (term) => {
            setSearch(term);
            state.reload();
          },
        }}
        loading={state.loading}
        options={choices}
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
