import { Button, Input, Select } from "antd";
import type { ReactNode } from "react";
import { DateInput } from "@mmos/ui";
import type { CashQuery } from "./cashApi";

export function CashFilters({ value, onChange, canFilterPayer = false, canFilterDates = false, showGrain = true, actions }: { canFilterDates?: boolean; canFilterPayer?: boolean; value: CashQuery; onChange: (value: CashQuery) => void; showGrain?: boolean; actions?: ReactNode }) {
  return <div className={`cash-filters${actions ? " cash-filters--with-actions" : ""}`}>
    {canFilterDates && <div className="cash-filter-field"><span>开始日期</span><DateInput aria-label="财务开始日期" value={value.date_from} onChange={(date) => onChange({ ...value, date_from: date || undefined })} /></div>}
    {canFilterDates && <div className="cash-filter-field"><span>结束日期</span><DateInput aria-label="财务结束日期" value={value.date_to} onChange={(date) => onChange({ ...value, date_to: date || undefined })} /></div>}
    {canFilterPayer && <div className="cash-filter-field cash-filter-payer"><span>收付款人</span><Input.Search aria-label="筛选收付款人" placeholder="全部收付款人，按完整名称筛选" allowClear onSearch={(payer) => onChange({ ...value, payer: payer.trim() || undefined })} /></div>}
    {showGrain && <div className="cash-filter-field cash-filter-grain"><span>趋势粒度</span><Select aria-label="现金趋势粒度" value={value.grain ?? "day"} onChange={(grain) => onChange({ ...value, grain })} options={[{ value: "day", label: "按日" }, { value: "month", label: "按自然月" }]} /></div>}
    {canFilterDates && <Button onClick={() => onChange({ ...value, date_from: undefined, date_to: undefined })}>全部日期</Button>}
    {actions && <div className="cash-filter-actions">{actions}</div>}
  </div>;
}
