import dayjs from "dayjs";
import { Button, Input, Select } from "antd";
import type { ReactNode } from "react";
import { DateInput } from "@mmos/ui";
import type { CashQuery } from "./cashApi";
import { BankAccountSelect } from '../banking/BankAccountField';

type CashFiltersProps = {
  value: CashQuery;
  onChange: (value: CashQuery) => void;
  canFilterPayer?: boolean;
  canFilterDates?: boolean;
  showGrain?: boolean;
  showPresets?: boolean;
  showBank?: boolean;
  children?: ReactNode;
  actions?: ReactNode;
  actionsLabel?: string;
};

export function CashFilters({ value, onChange, canFilterPayer = false, canFilterDates = false, showGrain = true, showPresets = false, showBank = false, children, actions, actionsLabel }: CashFiltersProps) {
  return <div className={`cash-filters${actions ? " cash-filters--with-actions" : ""}`}>
    {showBank && <div className="cash-filter-field"><span>银行账户</span><BankAccountSelect aria-label="筛选银行账户" value={value.bank_account_id} onChange={bank_account_id => onChange({ ...value, bank_account_id })} includeClosed allowClear /></div>}
    {canFilterDates && showPresets && <div className="cash-filter-field"><span>统计期间</span><Select aria-label="统计期间" value={undefined} placeholder="快捷选择" onChange={preset => {
      const today = dayjs(new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()));
      if (preset === "all") onChange({ ...value, date_from: undefined, date_to: undefined });
      else if (preset !== "custom") onChange({ ...value, date_from: (preset === "month" ? today.startOf("month") : preset === "year" ? today.startOf("year") : today).format("YYYY-MM-DD"), date_to: today.format("YYYY-MM-DD") });
    }} options={[{ value: "custom", label: "自定义日期" }, { value: "today", label: "今天" }, { value: "month", label: "本月" }, { value: "year", label: "本年" }, { value: "all", label: "全部日期" }]} /></div>}
    {canFilterDates && <div className="cash-filter-field"><span>开始日期</span><DateInput aria-label="财务开始日期" value={value.date_from} onChange={(date) => onChange({ ...value, date_from: date || undefined })} /></div>}
    {canFilterDates && <div className="cash-filter-field"><span>结束日期</span><DateInput aria-label="财务结束日期" value={value.date_to} onChange={(date) => onChange({ ...value, date_to: date || undefined })} /></div>}
    {canFilterPayer && <div className="cash-filter-field cash-filter-payer"><span>收付款人</span><Input.Search aria-label="筛选收付款人" placeholder="全部收付款人，按完整名称筛选" allowClear onSearch={(payer) => onChange({ ...value, payer: payer.trim() || undefined })} /></div>}
    {showGrain && <div className="cash-filter-field cash-filter-grain"><span>趋势粒度</span><Select aria-label="现金趋势粒度" value={value.grain ?? "day"} onChange={(grain) => onChange({ ...value, grain })} options={[{ value: "day", label: "按日" }, { value: "month", label: "按自然月" }]} /></div>}
    {canFilterDates && <Button onClick={() => onChange({ ...value, date_from: undefined, date_to: undefined })}>全部日期</Button>}
    {children}
    {actions && <div className="cash-filter-actions" role={actionsLabel ? "toolbar" : undefined} aria-label={actionsLabel}>{actions}</div>}
  </div>;
}
