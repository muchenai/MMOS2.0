import { DateRangePicker, useStickyStack } from "@mmos/ui";
import { useCallback, useRef, useState } from "react";
import { Alert, Button, Card, Input, Select, Space, Table, Tag } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { recruitmentApi, type RecruitmentRequest } from "./api";
import { loadRecruitmentPeriod } from "./recruitmentPeriod";
import { RecruitmentEntry } from "./RecruitmentEntry";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";

import { statuses, statusColors, deliveries, filterDeliveryStatuses } from "./recruitmentLabels";
import { RecruitmentRequestDetail, AssignmentDialog } from "./RecruitmentRequestDetail";

function representativeDeliveryStatus(row: RecruitmentRequest): string {
  const list = row.deliveries ?? [];
  if (!list.length) return "待回写";
  const failed = list.find(d => d.status === "FAILED");
  if (failed) return deliveries.FAILED;
  const running = list.find(d => d.status === "RUNNING");
  if (running) return deliveries.RUNNING;
  const pending = list.find(d => d.status === "PENDING");
  if (pending) return deliveries.PENDING;
  const last = list.at(-1)!;
  return deliveries[last.status] ?? last.status;
}

export default function RecruitmentPage({ path, navigate }: { path: string; navigate: (path: string) => void }) {
  const match = /^\/recruitment-requests\/(\d+)$/.exec(path);
  return match ? <RecruitmentRequestDetail key={match[1]} id={Number(match[1])} onBack={() => navigate("/recruitment-requests")} /> : <RecruitmentList navigate={navigate} />;
}

const listLayers = [".recruitment-list-filters"];
const applicationDateFormat = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" });

function applicationDayRange(daysAgo: number): [Dayjs, Dayjs] {
  const date = dayjs(applicationDateFormat.format(new Date())).subtract(daysAgo, "day");
  return [date, date];
}

function RecruitmentList({ navigate }: { navigate: (path: string) => void }) {
  const list = useRef<HTMLDivElement>(null);
  useStickyStack(list, listLayers);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<string>();
  const [hr, setHr] = useState<number>();
  const [page, setPage] = useState(1);
  const [submittedDates, setSubmittedDates] = useState<[Dayjs, Dayjs] | null>(null);
  const [recruitmentDates, setRecruitmentDates] = useState<[Dayjs, Dayjs] | null>(null);
  const submittedFrom = submittedDates?.[0].format("YYYY-MM-DD");
  const submittedTo = submittedDates?.[1].format("YYYY-MM-DD");
  const from = recruitmentDates?.[0].format("YYYY-MM-DD");
  const to = recruitmentDates?.[1].format("YYYY-MM-DD");
  const offset = recruitmentDates ? 0 : (page - 1) * 20;
  const [deliveryStatus, setDeliveryStatus] = useState<string>();
  const [selected, setSelected] = useState<RecruitmentRequest[]>([]);
  const [assignOpen, setAssignOpen] = useState(false);
  const options = useResource(useCallback((signal: AbortSignal) => recruitmentApi.options(signal), []), { refreshOnPermissionsChanged: true });
  const state = useResource(useCallback((signal: AbortSignal) => {
    const query = { search, status, hr_person_id: hr, submitted_from: submittedFrom, submitted_to: submittedTo, delivery_status: deliveryStatus, offset, limit: 20 };
    return from && to ? loadRecruitmentPeriod(query, from, to, signal) : recruitmentApi.list(query, signal);
  }, [search, status, hr, submittedFrom, submittedTo, deliveryStatus, offset, from, to]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true });
  return <Card ref={list} className="erp-sticky-list" title="招聘提报" extra={options.data?.capabilities.can_submit && <RecruitmentEntry source="RECRUITMENT" navigate={navigate} onSaved={() => { setPage(1); state.reload(); }} />}>
    <Space wrap role="search" aria-label="招聘提报筛选" className="recruitment-list-filters" style={{ width: "100%", paddingBlock: "8px 12px" }}>
      <Input.Search aria-label="搜索招聘提报" placeholder="搜索需求ID、需求归属、岗位或申请人" allowClear onSearch={value => { setSearch(value); setPage(1); setSelected([]); }} style={{ width: 280 }} />
      <Select aria-label="业务状态" placeholder="全部状态" allowClear value={status} options={Object.entries(statuses).map(([value, label]) => ({ value, label }))} style={{ width: 140 }} onChange={value => { setStatus(value); setPage(1); setSelected([]); }} />
      <Select aria-label="对接招聘HR" placeholder="全部HR" allowClear value={hr} showSearch optionFilterProp="label" options={options.data?.hr_people.map(person => ({ value: person.id, label: person.name }))} style={{ width: 160 }} onChange={value => { setHr(value); setPage(1); setSelected([]); }} />
      <DateRangePicker
        aria-label="申请时间范围"
        placeholder={["申请时间起", "申请时间止"]}
        style={{ width: 280, maxWidth: "100%" }}
        value={submittedDates}
        presets={[
          { label: "今天", value: () => applicationDayRange(0) },
          { label: "昨天", value: () => applicationDayRange(1) },
        ]}
        onChange={dates => {
          setSubmittedDates(dates?.[0] && dates[1] ? [dates[0], dates[1]] : null);
          setPage(1);
          setSelected([]);
        }}
      />
      <DateRangePicker
        aria-label="招聘期间"
        placeholder={["招聘期间起", "招聘期间止"]}
        style={{ width: 280, maxWidth: "100%" }}
        value={recruitmentDates}
        presets={[
          { label: "今天", value: () => applicationDayRange(0) },
          { label: "昨天", value: () => applicationDayRange(1) },
        ]}
        onChange={dates => {
          setRecruitmentDates(dates?.[0] && dates[1] ? [dates[0], dates[1]] : null);
          setPage(1);
          setSelected([]);
        }}
      />
      <Select aria-label="回写状态" placeholder="全部回写状态" allowClear value={deliveryStatus} options={Object.entries(filterDeliveryStatuses).map(([value, label]) => ({ value, label }))} style={{ width: 150 }} onChange={value => { setDeliveryStatus(value); setPage(1); setSelected([]); }} />
      {options.data?.capabilities.can_assign && <Button disabled={!selected.length} onClick={() => setAssignOpen(true)}>批量分配HR{selected.length ? `（${selected.length}）` : ""}</Button>}
    </Space>
    {state.error && state.data && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重新加载</Button>} />}
    {options.error && <Alert type="error" title={options.error.message} action={<Button onClick={options.reload}>重新加载目录</Button>} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<RecruitmentRequest> sticky rowKey="id" dataSource={state.data.items} scroll={{ x: 1580 }}
      rowSelection={options.data?.capabilities.can_assign ? { selectedRowKeys: selected.map(row => row.id), onChange: (_, rows) => setSelected(rows), getCheckboxProps: row => ({ disabled: !row.capabilities.can_assign }) } : undefined}
      pagination={{ current: page, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: value => { setPage(value); setSelected([]); } }}
      columns={[
        { title: "需求ID", width: 88, render: (_, row) => <Button type="link" onClick={() => navigate(`/recruitment-requests/${row.id}`)}>#{row.id}</Button> },
        { title: "需求归属", dataIndex: "ownership_name", width: 130, ellipsis: true }, { title: "岗位", dataIndex: "position_name", width: 130, ellipsis: true },
        { title: "人数", dataIndex: "headcount", width: 68 }, { title: "申请人", dataIndex: "applicant_name", width: 96 },
        { title: "申请部门", dataIndex: "department_name", width: 130, ellipsis: true }, { title: "申请时间", dataIndex: "submitted_at", width: 152, render: formatDateTime },
        { title: "优先级", width: 88, render: (_, row) => row.form.priority },
        { title: "业务状态", dataIndex: "status", width: 100, render: value => <Tag color={statusColors[value]}>{statuses[value] ?? value}</Tag> },
        { title: "对接HR", dataIndex: "hr_name", width: 96, render: (value, row) => value || (row.status === "PENDING_ASSIGNMENT" ? "待分配" : "—") },
        { title: "截止日期", dataIndex: "deadline", width: 116 },
        { title: "回写状态", width: 120, render: (_, row) => representativeDeliveryStatus(row) },
        { title: "操作", width: 160, fixed: "right", render: (_, row) => <Space size={4} wrap={false}><Button type="link" style={{ paddingInline: 4 }} onClick={() => navigate(`/recruitment-requests/${row.id}`)}>{row.capabilities.can_review ? "审批" : row.capabilities.can_resubmit ? "修改重提" : "查看"}</Button>{row.capabilities.can_assign && <Button size="small" onClick={() => { setSelected([row]); setAssignOpen(true); }}>分配HR</Button>}</Space> },
      ]} />}
    {assignOpen && <AssignmentDialog requests={selected} onClose={() => setAssignOpen(false)} onChanged={() => { state.reload(); setSelected([]); }} />}
  </Card>;
}
