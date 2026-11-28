import { Button, Modal, Table, Tooltip, Typography, type TableColumnsType } from "antd";
import { clickableRow } from "@mmos/ui";
import { useState, type ReactNode } from "react";
import type { PersonOutputDay, PersonOutputSummary } from "./projectPersonOutput";

type OutputRow = PersonOutputSummary | PersonOutputDay;

function quantity(row: OutputRow, field: "output" | "effectiveOutput") {
  if (row.quantityUnits.length === 1 && row.quantityUnits[0]) return row[field].value ?? "—";
  const known = row.quantitiesByUnit.filter(item => item.unit);
  const unknown = row.quantitiesByUnit.length - known.length;
  const parts = known.map(item => `${item[field].value ?? "—"} ${item.unit}`);
  if (unknown) parts.push(unknown === 1
    ? `${row.quantitiesByUnit.find(item => !item.unit)?.[field].value ?? "—"}（单位待核对）`
    : `${unknown} 条单位待核对`);
  return parts.join(" / ") || "—";
}

function amountColumns<T extends OutputRow>(cumulative: boolean): TableColumnsType<T> {
  return [
    { title: cumulative ? "累计产出量" : "产出量", key: "output", render: (_, row) => quantity(row, "output") },
    { title: cumulative ? "累计有效产出量" : "有效产出量", key: "effectiveOutput", render: (_, row) => quantity(row, "effectiveOutput") },
    { title: "产出表工时", key: "attendance", render: (_, row) => row.attendanceHours.value ?? "—" },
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

export function DailyOutputTable({ days }: { days: PersonOutputDay[] }) {
  return <Table<PersonOutputDay> size="small" rowKey="key" dataSource={days} scroll={{ x: 780 }}
    pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }}
    locale={{ emptyText: "当前范围暂无每日产量" }} columns={[
      { title: "日期", dataIndex: "date" },
      { title: "工作类型", key: "workTypes", render: (_, day) => day.workTypes.join("、") || "—" },
      ...amountColumns<PersonOutputDay>(false),
      { title: "确认状态", key: "statuses", render: (_, day) => day.confirmationStatuses.join("、") || "—" },
    ]} />;
}
