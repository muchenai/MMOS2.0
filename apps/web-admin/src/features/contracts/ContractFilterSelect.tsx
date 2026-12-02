import { useCallback, useEffect, useState } from 'react';
import { Select } from 'antd';
import { useResource } from '../projects/useResource';
import { contractsApi, type ContractFilterKind } from './api';

const OPTION_LIMIT = 100;

/**
 * Picks one exact value for a contract ledger filter. Options are read from the
 * server only once the dropdown first opens; typing searches on the server after
 * a 300ms pause, like the ledger's own search box.
 */
export function ContractFilterSelect({ kind, label, value, onChange }: {
  kind: ContractFilterKind;
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  const [active, setActive] = useState(false);
  const [typed, setTyped] = useState('');
  const [search, setSearch] = useState('');
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(typed.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [typed]);
  const loader = useCallback(
    (signal: AbortSignal) => active
      ? contractsApi.filterOptions(kind, { search, offset: 0, limit: OPTION_LIMIT }, signal)
      : Promise.resolve(undefined),
    [active, kind, search],
  );
  const state = useResource(loader, { preserveDataOnReload: true });
  const options = (state.data?.items ?? []).map(item => ({ value: item.value, label: item.label }));
  if (value && !options.some(option => option.value === value)) options.unshift({ value, label: value });
  const truncated = (state.data?.count ?? 0) > (state.data?.items.length ?? 0);
  // Give an explicit id: under tests the generated id is one fixed string, so the
  // Select would otherwise share it with the sync drawer title it labels.
  return <Select id={`contract-filter-${kind}`} aria-label={label} placeholder={label} allowClear value={value || undefined}
    popupMatchSelectWidth={280}
    showSearch={{ filterOption: false, onSearch: setTyped }}
    onOpenChange={open => {
      if (open) setActive(true);
      else { setTyped(''); setSearch(''); }
    }}
    loading={active && state.loading}
    notFoundContent={state.error ? '选项读取失败，请稍后重试' : active && state.loading ? '读取中…' : '暂无可选项'}
    popupRender={menu => <>
      {menu}
      {truncated && <div className="contract-filter-hint">仅列出前 {OPTION_LIMIT} 项，可输入关键字缩小范围</div>}
    </>}
    options={options}
    onChange={(next?: string) => onChange(next ?? '')} />;
}
