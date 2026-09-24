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
}: {
  kind: OptionKind;
  value?: number;
  onChange?: (value: number | undefined, label?: string) => void;
  id?: string;
  initialLabel?: string;
  disabled?: boolean;
}) {
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const loader = useCallback(
    (signal: AbortSignal) =>
      options(kind, { search, offset, limit: 20 }, signal),
    [kind, search, offset],
  );
  const state = useResource(loader);
  const rows = state.data?.items ?? [];
  const choices = rows.map((row) => ({ value: row.id, label: row.label }));
  if (value && !choices.some((row) => row.value === value))
    choices.unshift({ value, label: initialLabel ?? `已选 #${value}` });
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Select
        id={id}
        value={value}
        onChange={(next, option) => {
          const raw =
            option && !Array.isArray(option) ? option.label : undefined;
          onChange?.(
            typeof next === "number" ? next : undefined,
            typeof raw === "string" ? raw : undefined,
          );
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
        placeholder="搜索并选择"
      />
      {state.error && (
        <Alert
          type="error"
          title={state.error.message}
          action={<Button onClick={state.reload}>重试选项</Button>}
        />
      )}
      <Space size="small">
        <Button
          size="small"
          disabled={offset === 0 || state.loading}
          onClick={() => {
            setOffset((n) => Math.max(0, n - 20));
            state.reload();
          }}
        >
          上一页选项
        </Button>
        <span>
          {offset + 1}–{offset + rows.length} / {state.data?.count ?? 0}
        </span>
        <Button
          size="small"
          disabled={state.loading || offset + 20 >= (state.data?.count ?? 0)}
          onClick={() => {
            setOffset((n) => n + 20);
            state.reload();
          }}
        >
          下一页选项
        </Button>
      </Space>
    </Space>
  );
}
