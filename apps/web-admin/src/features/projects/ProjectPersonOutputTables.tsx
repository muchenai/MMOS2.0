import { Button, Empty, Modal, Segmented, Table, Tooltip, Typography, type TableColumnsType } from "antd";
import { clickableRow } from "@mmos/ui";
import { lazy, Suspense, useMemo, useState, type ReactNode } from "react";
import dayjs from "dayjs";
import type { TrendLine } from "./ProjectOutputTrend";
import type { PersonOutputDay, PersonOutputSummary } from "./projectPersonOutput";

type OutputRow = PersonOutputSummary | PersonOutputDay;
const Trend = lazy(() => import("./ProjectOutputTrend").then(module => ({ default: module.ProjectOutputTrend })));

function quantity(row: OutputRow, field: "output" | "effectiveOutput") {
  if (row.quantitiesByUnit.length <= 1) return row[field].value ?? "—";
  const groups = row.quantitiesByUnit;
  const breakdown = groups.map(item => `${item.unit || "未标单位"}：${item[field].value ?? "—"}`).join("；");
  return <Tooltip title={breakdown}><span>{groups.map(item => item[field].value ?? "—").join(" / ")}</span></Tooltip>;
}

function amountColumns<T extends OutputRow>(cumulative: boolean): TableColumnsType<T> {
  return [
    { title: cumulative ? "累计产出量" : "产出量", key: "output", render: (_, row) => quantity(row, "output") },
    { title: cumulative ? "累计有效产出量" : "有效产出量", key: "effectiveOutput", render: (_, row) => quantity(row, "effectiveOutput") },
    { title: "出勤工时", key: "attendance", render: (_, row) => row.attendanceHours.value ?? "—" },
    { title: "结算工时", key: "settlement", render: (_, row) => row.settlementHours.value ?? "—" },
  ];
}

export function PersonOutputTable({ people, category, dailyDetail }: {
  people: PersonOutputSummary[];
  category: (kind: string | null) => ReactNode;
  dailyDetail: (person: PersonOutputSummary) => ReactNode;
}) {
  const [selectedKey, setSelectedKey] = useState<string>();
  const selected = people.find(person => person.key === selectedKey && person.canViewPerson);
  return <>
    <Table<PersonOutputSummary> size="small" rowKey="key" dataSource={people}
      scroll={{ x: 820 }} pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }}
      locale={{ emptyText: "当前范围暂无人员产出明细" }}
      onRow={person => person.canViewPerson ? clickableRow(() => setSelectedKey(person.key)) : {}}
      columns={[
        { title: "姓名", key: "name", render: (_, person) => <>
          {person.canViewPerson
            ? <Button type="link" style={{ padding: 0, height: "auto" }} onClick={() => setSelectedKey(person.key)}>{person.name}</Button>
            : <Tooltip title={person.accessReason}><span>{person.name}</span></Tooltip>}
          {person.employeeNo && <div><Typography.Text type="secondary">{person.employeeNo}</Typography.Text></div>}
        </> },
        { title: "人员类型", key: "category", render: (_, person) => category(person.category) },
        { title: "产出天数", dataIndex: "dayCount" },
        ...amountColumns<PersonOutputSummary>(true),
        { title: "最近产出日期", dataIndex: "lastDate" },
      ]} />
    {selected && <Modal title={selected.name + " · 每日产量"} open centered width={960} footer={null}
      onCancel={() => setSelectedKey(undefined)}>{dailyDetail(selected)}</Modal>}
  </>;
}

type DailyViewProps = { days: PersonOutputDay[]; from?: string; to?: string };

function PersonDailyTrend({ days, from, to }: DailyViewProps) {
  const { dates, lines } = useMemo(() => {
    const byUnit = new Map<string, TrendLine>();
    for (const day of days) {
      for (const group of day.quantitiesByUnit) {
        let line = byUnit.get(group.key);
        if (!line) {
          line = { name: group.unit || "未标单位", days: new Map() };
          byUnit.set(group.key, line);
        }
        line.days.set(day.date, { effective: group.effectiveOutput.value, total: group.output.value });
      }
    }
    const series = [...byUnit.values()];
    const recorded = days.map(day => day.date).sort();
    const first = from ?? recorded[0];
    const last = to ?? recorded.at(-1);
    const dates: string[] = [];
    if (first && last && days.length) {
      const length = dayjs(last).diff(dayjs(first), "day") + 1;
      const start = dayjs(first);
      for (let i = 0; i < length; i++) dates.push(start.add(i, "day").format("YYYY-MM-DD"));
    }
    return { dates, lines: series };
  }, [days, from, to]);
  const hasValues = lines.some(line => [...line.days.values()].some(point => point.effective !== null || point.total !== null));
  return hasValues ? <Suspense fallback={<p>加载趋势图…</p>}><Trend dates={dates} lines={lines} showTotal /></Suspense>
    : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前范围暂无产量数据" />;
}

export function DailyOutputViews(props: DailyViewProps) {
  const [view, setView] = useState("table");
  return <>
    <Segmented aria-label="个人产量视图" value={view} onChange={setView} style={{ marginBottom: 12 }}
      options={[{ value: "table", label: "明细表" }, { value: "trend", label: "产量趋势" }]} />
    {view === "table" ? <DailyOutputTable days={props.days} /> : <PersonDailyTrend {...props} />}
  </>;
}

function DailyOutputTable({ days }: { days: PersonOutputDay[] }) {
  return <Table<PersonOutputDay> size="small" rowKey="key" dataSource={days} scroll={{ x: 780 }}
    pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }}
    locale={{ emptyText: "当前范围暂无每日产量" }} columns={[
      { title: "日期", dataIndex: "date" },
      { title: "工作类型", key: "workTypes", render: (_, day) => day.workTypes.join("、") || "—" },
      ...amountColumns<PersonOutputDay>(false),
      { title: "确认状态", key: "statuses", render: (_, day) => day.confirmationStatuses.join("、") || "—" },
    ]} />;
}
