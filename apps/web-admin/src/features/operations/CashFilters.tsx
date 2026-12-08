import dayjs from "dayjs";
import { Button, Select } from "antd";
import { useRef, useState, type ReactNode } from "react";
import { DateInput, DateRangePicker } from "@mmos/ui";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import type { CashQuery } from "./cashApi";
import { BankAccountSelect } from '../banking/BankAccountField';

type CashFiltersProps = {
  value: CashQuery;
  onChange: (value: CashQuery) => void;
  canFilterPayer?: boolean;
  canFilterDates?: boolean;
  showGrain?: boolean;
  showPresets?: boolean;
  presetName?: string;
  onPresetChange?: (preset: string) => void;
  showClear?: boolean;
  onClear?: () => void;
  showBank?: boolean;
  children?: ReactNode;
  actions?: ReactNode;
  actionsLabel?: string;
  /** One inline row: labels become placeholders, for viewport-locked list chrome. */
  compact?: boolean;
};

export function CashFilters({ value, onChange, canFilterPayer = false, canFilterDates = false, showGrain = true, showPresets = false, presetName: controlledPreset, onPresetChange, showClear = false, onClear, showBank = false, children, actions, actionsLabel, compact = false }: CashFiltersProps) {
  const [localPreset, setLocalPreset] = useState(() => value.date_from || value.date_to ? "custom" : "all");
  const [draftDates, setDraftDates] = useState<{ date_from?: string; date_to?: string } | null>(null);
  const [dateError, setDateError] = useState("");
  const presetName = controlledPreset ?? localPreset;
  const setPresetName = (next: string) => {
    if (onPresetChange) onPresetChange(next);
    else setLocalPreset(next);
  };
  const startField = useRef<HTMLDivElement>(null);
  const displayedFrom = draftDates ? draftDates.date_from : value.date_from;
  const displayedTo = draftDates ? draftDates.date_to : value.date_to;
  function applyDates(nextFrom: string | undefined, nextTo: string | undefined, preset: string) {
    setPresetName(preset);
    if (nextFrom && nextTo && nextFrom > nextTo) {
      setDraftDates({ date_from: nextFrom, date_to: nextTo });
      setDateError("开始日期不能晚于结束日期");
      return;
    }
    setDraftDates(null);
    setDateError("");
    onChange({ ...value, date_from: nextFrom, date_to: nextTo });
  }
  function changeDate(field: "date_from" | "date_to", date: string | null) {
    const nextFrom = field === "date_from" ? date || undefined : displayedFrom;
    const nextTo = field === "date_to" ? date || undefined : displayedTo;
    applyDates(nextFrom, nextTo, "custom");
  }
  const label = (text: string) => compact ? null : <span>{text}</span>;
  return <div className={`cash-filters${actions ? " cash-filters--with-actions" : ""}${compact ? " cash-filters--compact" : ""}`}>
    {showBank && <div className="cash-filter-field cash-filter-bank">{label("银行账户")}<BankAccountSelect aria-label="筛选银行账户" placeholder={compact ? "全部银行账户" : undefined} value={value.bank_account_id} onChange={bank_account_id => onChange({ ...value, bank_account_id })} includeClosed allowClear compact={compact} /></div>}
    {canFilterDates && showPresets && <div className="cash-filter-field">{label("统计期间")}<Select aria-label="统计期间" value={presetName} onChange={preset => {
      if (preset === "custom") {
        setPresetName("custom");
        startField.current?.querySelector("input")?.focus();
        return;
      }
      const today = dayjs(new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()));
      if (preset === "all") applyDates(undefined, undefined, "all");
      else applyDates((preset === "month" ? today.startOf("month") : preset === "year" ? today.startOf("year") : today).format("YYYY-MM-DD"), today.format("YYYY-MM-DD"), preset);
    }} options={[{ value: "custom", label: "自定义日期" }, { value: "today", label: "今天" }, { value: "month", label: "本月" }, { value: "year", label: "本年" }, { value: "all", label: "全部日期" }]} /></div>}
    {canFilterDates && showPresets && <div className="cash-filter-field" ref={startField}>{label("开始日期")}<DateInput aria-label="财务开始日期" placeholder="不限开始日期" status={dateError ? "error" : undefined} value={displayedFrom} onChange={date => changeDate("date_from", date)} /></div>}
    {canFilterDates && showPresets && <div className="cash-filter-field">{label("结束日期")}<DateInput aria-label="财务结束日期" placeholder="不限结束日期" status={dateError ? "error" : undefined} value={displayedTo} onChange={date => changeDate("date_to", date)} /></div>}
    {/* Clearing the range drops both bounds, which the journal API reads as all dates. */}
    {canFilterDates && !showPresets && <div className="cash-filter-field cash-filter-dates">{label("收付日期")}<DateRangePicker aria-label="财务日期范围" allowEmpty={[true, true]} status={dateError ? "error" : undefined} value={[displayedFrom ? dayjs(displayedFrom) : null, displayedTo ? dayjs(displayedTo) : null]} onChange={dates => applyDates(dates?.[0]?.format("YYYY-MM-DD") || undefined, dates?.[1]?.format("YYYY-MM-DD") || undefined, "custom")} /></div>}
    {canFilterPayer && <div className="cash-filter-field cash-filter-payer">{label("收付款方")}<ControlledSearchInput value={value.payer ?? ""} aria-label="筛选收付款方" placeholder={compact ? "收付款方" : "全部收付款方，按完整名称筛选"} title={compact ? "按完整名称筛选收付款方" : undefined} onSearch={(payer) => onChange({ ...value, payer: payer || undefined })} /></div>}
    {showGrain && <div className="cash-filter-field cash-filter-grain">{label("趋势粒度")}<Select aria-label="现金趋势粒度" value={value.grain ?? "day"} onChange={(grain) => onChange({ ...value, grain })} options={[{ value: "day", label: "按日" }, { value: "month", label: "按自然月" }]} /></div>}
    {children}
    {showClear && onClear && <Button onClick={() => { setDraftDates(null); setDateError(""); onClear(); }}>清除条件</Button>}
    {actions && <div className="cash-filter-actions" role={actionsLabel ? "toolbar" : undefined} aria-label={actionsLabel}>{actions}</div>}
    {dateError && <div role="alert" className="cash-filter-error">{dateError}</div>}
  </div>;
}
