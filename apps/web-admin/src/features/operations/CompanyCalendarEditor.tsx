import { useCallback, useState } from "react";
import { Alert, Button, Select, Space, Table, Tag, Typography } from "antd";
import { DatePicker } from "@mmos/ui";
import dayjs from "dayjs";
import type { Key } from "react";
import { ApiError } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { sourceApi, type SourceOptions } from "./sourceApi";
import { CompanyCalendarAutomation } from "./CompanyCalendarAutomation";

export function CompanyCalendarEditor({ companies }: { companies: SourceOptions["companies"] }) {
  const [companyId, setCompanyId] = useState<number>();
  const [month, setMonth] = useState(() => dayjs().format("YYYY-MM"));
  const [calendarRevision, setCalendarRevision] = useState(0);
  const [manualRevision, setManualRevision] = useState(0);
  const [denied, setDenied] = useState<Error>();
  const deny = useCallback((error: Error) => setDenied(error), []);
  if (denied) return <Alert type="error" title={denied.message} />;
  return <div className="cash-overview">
    <Alert type="info" showIcon title="明确维护公司工作日历" description="可预览并确认生成全年日历，或批量人工维护。未生成、未登记的日期仍保持缺失；人工维护优先于自动刷新。" />
    <Space wrap><Select aria-label="日历所属公司" value={companyId} onChange={setCompanyId} placeholder="请选择公司" style={{ minWidth: 240 }} options={companies.map((item) => ({ value: item.id, label: item.label }))} /><DatePicker aria-label="日历月份" picker="month" format="YYYY-MM" value={dayjs(`${month}-01`)} allowClear={false} onChange={(value) => { if (value) setMonth(value.format("YYYY-MM")); }} /></Space>
    {companyId === undefined ? <Alert type="info" title="请选择日历所属公司" /> : <>
      <CompanyCalendarAutomation key={`annual:${companyId}:${month.slice(0, 4)}:${manualRevision}`} companyId={companyId} year={Number(month.slice(0, 4))} onApplied={() => setCalendarRevision((value) => value + 1)} onDenied={deny} />
      <CalendarMonth key={`${companyId}:${month}:${calendarRevision}`} companyId={companyId} month={month} onDenied={deny} onSaved={() => setManualRevision((value) => value + 1)} />
    </>}
  </div>;
}

function CalendarMonth({ companyId, month, onDenied, onSaved }: { companyId: number; month: string; onDenied: (error: Error) => void; onSaved: () => void }) {
  const start = `${month}-01`;
  const end = dayjs(start).endOf("month").format("YYYY-MM-DD");
  const state = useResource(useCallback(async (signal) => {
    try { return await sourceApi.calendar({ company_id: companyId, date_from: start, date_to: end }, signal); }
    catch (error) { if (error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied(error); throw error; }
  }, [companyId, start, end, onDenied]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(onDenied);
  const [selected, setSelected] = useState<Key[]>([]);
  const [notice, setNotice] = useState<{ message: string; failed: boolean }>();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const current = new Map(state.data.items.map((row) => [row.day, row]));
  const days = Array.from({ length: dayjs(start).daysInMonth() }, (_, index) => {
    const day = dayjs(start).add(index, "day").format("YYYY-MM-DD");
    return { ...current.get(day), day, is_working_day: current.get(day)?.is_working_day ?? null, version: current.get(day)?.version ?? null };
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
      if (saved) onSaved();
    });
  };
  return <>
    {notice && <Alert showIcon type={notice.failed ? "warning" : "success"} title={notice.message} />}
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Typography.Text>当前月份有 {days.filter((row) => row.is_working_day === null).length} 天未登记；已选择 {selected.length} 天。</Typography.Text>
    <Space wrap><Button disabled={!selected.length || mutation.pending} loading={mutation.pending} onClick={() => save(true)}>标记选中日为工作日</Button><Button disabled={!selected.length || mutation.pending} loading={mutation.pending} onClick={() => save(false)}>标记选中日为休息日</Button><Button disabled={mutation.pending} onClick={state.reload}>重新读取日历</Button></Space>
    <Table rowKey="day" size="small" scroll={{ x: 680 }} pagination={false} dataSource={days} rowSelection={{ selectedRowKeys: selected, onChange: setSelected, getCheckboxProps: (row) => ({ disabled: mutation.pending, "aria-label": `选择 ${row.day}` }) }} columns={[
      { title: "日期", dataIndex: "day" }, { title: "状态", dataIndex: "is_working_day", render: (value: boolean | null) => <Tag color={value === null ? "orange" : value ? "blue" : "default"}>{value === null ? "未登记" : value ? "工作日" : "休息日"}</Tag> }, { title: "版本", dataIndex: "version", render: (value: number | null) => value ?? "—" },
      { title: "类别", dataIndex: "category", render: (value?: string) => ({ WEEKDAY: "普通工作日", WEEKEND: "周末休息", HOLIDAY: "节假日", MAKEUP: "调休工作日", MANUAL: "人工维护" })[value as "MANUAL"] ?? "—" },
      { title: "节假日", dataIndex: "holiday_name" },
      { title: "来源", render: (_, row) => row.source === "HOLIDAY_CN" ? <a href={row.source_url} title={`SHA256 ${row.digest}`} target="_blank" rel="noreferrer">自动 · {row.digest?.slice(0, 8)}</a> : row.is_working_day === null ? "—" : "人工" },
    ]} />
  </>;
}
