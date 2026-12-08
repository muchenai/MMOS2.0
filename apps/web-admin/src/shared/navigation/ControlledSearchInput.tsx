import { useState, type ComponentProps } from "react";
import { Input } from "antd";

type SearchProps = Omit<
  ComponentProps<typeof Input.Search>,
  "value" | "defaultValue" | "onChange" | "onSearch"
> & {
  value: string;
  onSearch: (value: string) => void;
  /** Optional callback fired whenever the visible input draft changes. */
  onDraftChange?: (value: string) => void;
  /** Trim whitespace on search submission. Default true. */
  trim?: boolean;
  /** Also trigger onSearch("") when the input is cleared via keyboard backspace. Default false (allowClear icon always triggers onSearch("")). */
  submitOnEmptyChange?: boolean;
};

/**
 * Controlled Input.Search that keeps its visible input aligned whenever external `value`
 * changes (e.g. restoring persisted filters, clearing filters, or popstate) without
 * remounting or losing focus.
 */
export function ControlledSearchInput({
  value,
  onSearch,
  onDraftChange,
  trim = true,
  allowClear = true,
  submitOnEmptyChange = false,
  ...rest
}: SearchProps) {
  const [draftState, setDraftState] = useState<{ committed: string; text: string }>({
    committed: value,
    text: value,
  });

  const text = draftState.committed === value ? draftState.text : value;

  return (
    <Input.Search
      {...rest}
      allowClear={allowClear}
      value={text}
      onChange={(event) => {
        const nextText = event.target.value;
        setDraftState({ committed: value, text: nextText });
        onDraftChange?.(nextText);
        if (submitOnEmptyChange && nextText === "" && value !== "") {
          onSearch("");
        }
      }}
      onSearch={(raw, _event, info) => {
        if (submitOnEmptyChange && info?.source === "clear") return;
        const next = trim ? raw.trim() : raw;
        setDraftState({ committed: next, text: next });
        onSearch(next);
      }}
    />
  );
}
