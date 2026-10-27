import { Button, Input, Select, Space } from "antd";
import { DateInput } from "@mmos/ui";
import type { CashQuery } from "./cashApi";

export function CashFilters({ value, onChange, showGrain = true }: { value: CashQuery; onChange: (value: CashQuery) => void; showGrain?: boolean }) {
  return <Space wrap className="cash-filters">
    <DateInput aria-label="财务开始日期" value={value.date_from} onChange={(date) => onChange({ ...value, date_from: date || undefined })} />
    <span>至</span><DateInput aria-label="财务结束日期" value={value.date_to} onChange={(date) => onChange({ ...value, date_to: date || undefined })} />
    <Input.Search aria-label="筛选收付款人" placeholder="全部收付款人，按完整名称筛选" allowClear style={{ width: 280 }} onSearch={(payer) => onChange({ ...value, payer: payer.trim() || undefined })} />
    {showGrain && <Select aria-label="现金趋势粒度" value={value.grain ?? "day"} onChange={(grain) => onChange({ ...value, grain })} options={[{ value: "day", label: "按日" }, { value: "month", label: "按自然月" }]} style={{ width: 120 }} />}
    <Button onClick={() => onChange({ ...value, date_from: undefined, date_to: undefined })}>全部日期</Button>
  </Space>;
}
