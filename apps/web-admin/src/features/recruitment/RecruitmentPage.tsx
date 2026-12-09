import { DateRangePicker, EntityListPage } from "@mmos/ui";
import { useCallback, useState } from "react";
import { Alert, Button, Input, Select, Space, Table, Tag } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { recruitmentApi, type RecruitmentRequest } from "./api";
import { loadRecruitmentPeriod } from "./recruitmentPeriod";
import { RecruitmentEntry } from "./RecruitmentEntry";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";

import { statuses, statusColors, representativeDeliveryStatus, filterDeliveryStatuses } from "./recruitmentLabels";
import { RecruitmentRequestDetail, AssignmentDialog } from "./RecruitmentRequestDetail";
import { usePersistedListState } from "../../shared/navigation/listFilterPersistence";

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

type RecruitmentPersistedState = {
  search: string;
  status?: string;
  hr?: number;
  page: number;
  submittedFrom?: string;
  submittedTo?: string;
  from?: string;
  to?: string;
  deliveryStatus?: string;
};

function RecruitmentList({ navigate }: { navigate: (path: string) => void }) {
  const [persisted, setPersisted, resetPersisted] = usePersistedListState<RecruitmentPersistedState>(
    "hr:recruitment-requests",
    { search: "", page: 1 },
  );
  const { search, status, hr, page, submittedFrom, submittedTo, from, to, deliveryStatus } = persisted;
  const [searchInput, setSearchInput] = useState(search);
  const submittedDates: [Dayjs, Dayjs] | null =
    submittedFrom && submittedTo ? [dayjs(submittedFrom), dayjs(submittedTo)] : null;
  const recruitmentDates: [Dayjs, Dayjs] | null =
    from && to ? [dayjs(from), dayjs(to)] : null;
  const offset = recruitmentDates ? 0 : (page - 1) * 20;
  const [selected, setSelected] = useState<RecruitmentRequest[]>([]);
  const [assignOpen, setAssignOpen] = useState(false);
  const options = useResource(useCallback((signal: AbortSignal) => recruitmentApi.options(signal), []), { refreshOnPermissionsChanged: true });
  const state = useResource(useCallback((signal: AbortSignal) => {
    const query = { search, status, hr_person_id: hr, submitted_from: submittedFrom, submitted_to: submittedTo, delivery_status: deliveryStatus, offset, limit: 20 };
    return from && to ? loadRecruitmentPeriod(query, from, to, signal) : recruitmentApi.list(query, signal);
  }, [search, status, hr, submittedFrom, submittedTo, deliveryStatus, offset, from, to]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true });
  return <EntityListPage title="招聘提报" showHeader={false} className="erp-sticky-list" stickyLayers={listLayers} filters={
    <Space wrap role="search" aria-label="招聘提报筛选" className="recruitment-list-filters" style={{ width: "100%", justifyContent: "space-between", paddingBlock: "4px 8px" }}>
      <Space wrap>
        <Input.Search aria-label="搜索招聘提报" placeholder="搜索需求ID、需求归属、岗位或申请人" allowClear value={searchInput} onChange={event => { const value = event.target.value; setSearchInput(value); if (!value && search) { setPersisted(prev => ({ ...prev, search: "", page: 1 })); setSelected([]); } }} onSearch={value => { setPersisted(prev => ({ ...prev, search: value, page: 1 })); setSelected([]); }} style={{ width: 280 }} />
        <Select aria-label="业务状态" placeholder="全部状态" allowClear value={status} options={Object.entries(statuses).map(([value, label]) => ({ value, label }))} style={{ width: 140 }} onChange={value => { setPersisted(prev => ({ ...prev, status: value, page: 1 })); setSelected([]); }} />
        <Select aria-label="对接招聘HR" placeholder="全部HR" allowClear value={hr} showSearch optionFilterProp="label" options={options.data?.hr_people.map(person => ({ value: person.id, label: person.name }))} style={{ width: 160 }} onChange={value => { setPersisted(prev => ({ ...prev, hr: value, page: 1 })); setSelected([]); }} />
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
            setPersisted(prev => ({
              ...prev,
              submittedFrom: dates?.[0] && dates?.[1] ? dates[0].format("YYYY-MM-DD") : undefined,
              submittedTo: dates?.[0] && dates?.[1] ? dates[1].format("YYYY-MM-DD") : undefined,
              page: 1,
            }));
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
            setPersisted(prev => ({
              ...prev,
              from: dates?.[0] && dates?.[1] ? dates[0].format("YYYY-MM-DD") : undefined,
              to: dates?.[0] && dates?.[1] ? dates[1].format("YYYY-MM-DD") : undefined,
              page: 1,
            }));
            setSelected([]);
          }}
        />
        <Select aria-label="回写状态" placeholder="全部回写状态" allowClear value={deliveryStatus} options={Object.entries(filterDeliveryStatuses).map(([value, label]) => ({ value, label }))} style={{ width: 150 }} onChange={value => { setPersisted(prev => ({ ...prev, deliveryStatus: value, page: 1 })); setSelected([]); }} />
        <Button onClick={() => { setSearchInput(""); resetPersisted(); setSelected([]); }}>重置</Button>
      </Space>
      <Space wrap>
        {options.data?.capabilities.can_assign && <Button disabled={!selected.length} onClick={() => setAssignOpen(true)}>批量分配HR{selected.length ? `（${selected.length}）` : ""}</Button>}
        {options.data?.capabilities.can_submit && <RecruitmentEntry source="RECRUITMENT" optionsData={options.data} navigate={navigate} onSaved={() => { setPersisted(prev => ({ ...prev, page: 1 })); state.reload(); }} />}
      </Space>
    </Space>
  }>
    {state.error && state.data && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重新加载</Button>} />}
    {options.error && <Alert type="error" title={options.error.message} action={<Button onClick={options.reload}>重新加载目录</Button>} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<RecruitmentRequest> sticky rowKey="id" dataSource={state.data.items} scroll={{ x: 1508 }}
      rowSelection={options.data?.capabilities.can_assign ? { selectedRowKeys: selected.map(row => row.id), onChange: (_, rows) => setSelected(rows), getCheckboxProps: row => ({ disabled: !row.capabilities.can_assign }) } : undefined}
      pagination={{ current: page, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: value => { setPersisted(prev => ({ ...prev, page: value })); setSelected([]); } }}
      columns={[
        { title: "需求ID", width: 80, render: (_, row) => <Button type="link" style={{ paddingInline: 0 }} onClick={() => navigate(`/recruitment-requests/${row.id}`)}>#{row.id}</Button> },
        { title: "需求归属", dataIndex: "ownership_name", width: 170, ellipsis: true },
        { title: "岗位", dataIndex: "position_name", width: 140, ellipsis: true },
        { title: "人数", dataIndex: "headcount", width: 68 },
        { title: "业务状态", dataIndex: "status", width: 96, render: value => <Tag color={statusColors[value]}>{statuses[value] ?? value}</Tag> },
        { title: "对接HR", dataIndex: "hr_name", width: 96, render: (value, row) => value || (row.status === "PENDING_ASSIGNMENT" ? "待分配" : "—") },
        { title: "截止日期", dataIndex: "deadline", width: 112 },
        { title: "飞书同步状态", width: 116, render: (_, row) => representativeDeliveryStatus(row.deliveries) },
        { title: "申请人", dataIndex: "applicant_name", width: 96 },
        { title: "申请部门", dataIndex: "department_name", width: 130, ellipsis: true },
        { title: "申请时间", dataIndex: "submitted_at", width: 152, render: formatDateTime },
        { title: "优先级", width: 88, render: (_, row) => row.form.priority },
        { title: "操作", width: 152, fixed: "right", render: (_, row) => <Space size={4} wrap={false}><Button type="link" style={{ paddingInline: 4 }} onClick={() => navigate(`/recruitment-requests/${row.id}`)}>{row.capabilities.can_review ? "审批" : row.capabilities.can_resubmit ? "修改重提" : "查看"}</Button>{row.capabilities.can_assign && <Button size="small" onClick={() => { setSelected([row]); setAssignOpen(true); }}>分配HR</Button>}</Space> },
      ]} />}
    {assignOpen && <AssignmentDialog requests={selected} onClose={() => setAssignOpen(false)} onChanged={() => { state.reload(); setSelected([]); }} />}
  </EntityListPage>;
}
