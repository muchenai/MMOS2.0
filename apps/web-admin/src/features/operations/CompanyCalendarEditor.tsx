import { useCallback, useState } from "react";
import { Alert, Button, Select, Space, Table, Tag, Typography } from "antd";
import { DatePicker } from "@mmos/ui";
import dayjs from "dayjs";
import type { Key } from "react";
import { ApiError } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { sourceApi, type SourceOptions } from "./sourceApi";

export function CompanyCalendarEditor({ companies }: { companies: SourceOptions["companies"] }) {
  const [companyId, setCompanyId] = useState<number>();
  const [month, setMonth] = useState(() => dayjs().format("YYYY-MM"));
  return <div className="cash-overview">
    <Alert type="info" showIcon title="每一天都需要明确登记" description="未登记的日期保持缺失，不自动把周末视为休息日，也不推断法定节假日或调休。" />
    <Space wrap><Select aria-label="日历所属公司" value={companyId} onChange={setCompanyId} placeholder="请选择公司" style={{ minWidth: 240 }} options={companies.map((item) => ({ value: item.id, label: item.label }))} /><DatePicker aria-label="日历月份" picker="month" format="YYYY-MM" value={dayjs(`${month}-01`)} allowClear={false} onChange={(value) => { if (value) setMonth(value.format("YYYY-MM")); }} /></Space>
    {companyId === undefined ? <Alert type="info" title="请选择日历所属公司" /> : <CalendarMonth key={`${companyId}:${month}`} companyId={companyId} month={month} />}
  </div>;
}

function CalendarMonth({ companyId, month }: { companyId: number; month: string }) {
  const start = `${month}-01`;
  const end = dayjs(start).endOf("month").format("YYYY-MM-DD");
  const state = useResource(useCallback((signal) => sourceApi.calendar({ company_id: companyId, date_from: start, date_to: end }, signal), [companyId, start, end]));
  const mutation = useMutation(state.deny);
  const [selected, setSelected] = useState<Key[]>([]);
  const [notice, setNotice] = useState<{ message: string; failed: boolean }>();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const current = new Map(state.data.items.map((row) => [row.day, row]));
  const days = Array.from({ length: dayjs(start).daysInMonth() }, (_, index) => {
    const day = dayjs(start).add(index, "day").format("YYYY-MM-DD");
    return { day, is_working_day: current.get(day)?.is_working_day ?? null, version: current.get(day)?.version ?? null };
  });
  const save = (working: boolean) => {
    const snapshot = selected.map((key) => days.find((row) => row.day === String(key))).filter((row) => row !== undefined);
    void mutation.run(async () => {
      const failed: string[] = [];
      let saved = 0;
      for (const row of snapshot) {
        try { await sourceApi.saveDay({ company_id: companyId, day: row.day, is_working_day: working, version: row.version }); saved++; }
        catch (error) {
          if (error instanceof ApiError && [401, 403, 404].includes(error.status)) throw error;
          failed.push(row.day);
        }
      }
      return { saved, failed };
    }, ({ saved, failed }) => {
      setSelected(failed);
      setNotice({ message: `已保存 ${saved} 天${failed.length ? `；${failed.length} 天保存失败，请核对最新版本后重试：${failed.join("、")}` : "，公司日历已更新。"}`, failed: failed.length > 0 });
      state.reload();
    });
  };
  return <>
    {notice && <Alert showIcon type={notice.failed ? "warning" : "success"} title={notice.message} />}
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Typography.Text>当前月份有 {days.filter((row) => row.is_working_day === null).length} 天未登记；已选择 {selected.length} 天。</Typography.Text>
    <Space wrap><Button disabled={!selected.length || mutation.pending} loading={mutation.pending} onClick={() => save(true)}>标记选中日为工作日</Button><Button disabled={!selected.length || mutation.pending} loading={mutation.pending} onClick={() => save(false)}>标记选中日为休息日</Button><Button disabled={mutation.pending} onClick={state.reload}>重新读取日历</Button></Space>
    <Table rowKey="day" size="small" pagination={false} dataSource={days} rowSelection={{ selectedRowKeys: selected, onChange: setSelected, getCheckboxProps: (row) => ({ disabled: mutation.pending, "aria-label": `选择 ${row.day}` }) }} columns={[
      { title: "日期", dataIndex: "day" }, { title: "状态", dataIndex: "is_working_day", render: (value: boolean | null) => <Tag color={value === null ? "orange" : value ? "blue" : "default"}>{value === null ? "未登记" : value ? "工作日" : "休息日"}</Tag> }, { title: "版本", dataIndex: "version", render: (value: number | null) => value ?? "—" },
    ]} />
  </>;
}
