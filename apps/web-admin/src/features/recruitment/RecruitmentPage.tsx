import { DateInput } from "@mmos/ui";
import { useCallback, useState } from "react";
import { Alert, Button, Card, Input, Select, Space, Table, Tag } from "antd";
import { recruitmentApi, type RecruitmentRequest } from "./api";
import { RecruitmentEntry } from "./RecruitmentEntry";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";

import { statuses, deliveries } from "./recruitmentLabels";
import { RecruitmentRequestDetail, AssignmentDialog } from "./RecruitmentRequestDetail";

export default function RecruitmentPage({ path, navigate }: { path: string; navigate: (path: string) => void }) {
  const match = /^\/recruitment-requests\/(\d+)$/.exec(path);
  return match ? <RecruitmentRequestDetail key={match[1]} id={Number(match[1])} onBack={() => navigate("/recruitment-requests")} /> : <RecruitmentList navigate={navigate} />;
}

function RecruitmentList({ navigate }: { navigate: (path: string) => void }) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<string>();
  const [hr, setHr] = useState<number>();
  const [page, setPage] = useState(1);
  const [submittedFrom, setSubmittedFrom] = useState("");
  const [submittedTo, setSubmittedTo] = useState("");
  const [deliveryStatus, setDeliveryStatus] = useState<string>();
  const [selected, setSelected] = useState<RecruitmentRequest[]>([]);
  const [assignOpen, setAssignOpen] = useState(false);
  const options = useResource(useCallback((signal: AbortSignal) => recruitmentApi.options(signal), []), { refreshOnPermissionsChanged: true });
  const state = useResource(useCallback((signal: AbortSignal) => recruitmentApi.list({ search, status, hr_person_id: hr, submitted_from: submittedFrom || undefined, submitted_to: submittedTo || undefined, delivery_status: deliveryStatus, offset: (page - 1) * 20, limit: 20 }, signal), [search, status, hr, page, submittedFrom, submittedTo, deliveryStatus]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true });
  return <Card title="招聘提报" extra={options.data?.capabilities.can_submit && <RecruitmentEntry source="RECRUITMENT" />}>
    <Space wrap style={{ marginBottom: 20 }}>
      <Input.Search aria-label="搜索招聘提报" placeholder="搜索项目、岗位或申请人" allowClear onSearch={value => { setSearch(value); setPage(1); setSelected([]); }} style={{ width: 280 }} />
      <Select aria-label="业务状态" placeholder="全部状态" allowClear value={status} options={Object.entries(statuses).map(([value, label]) => ({ value, label }))} style={{ width: 150 }} onChange={value => { setStatus(value); setPage(1); setSelected([]); }} />
      <Select aria-label="对接招聘HR" placeholder="全部HR" allowClear value={hr} showSearch optionFilterProp="label" options={options.data?.hr_people.map(person => ({ value: person.id, label: person.name }))} style={{ width: 180 }} onChange={value => { setHr(value); setPage(1); setSelected([]); }} />
      <label>申请开始日期 <DateInput aria-label="申请开始日期" value={submittedFrom} onChange={value => { setSubmittedFrom(value ?? ""); setPage(1); setSelected([]); }} style={{ width: 160 }} /></label>
      <label>申请结束日期 <DateInput aria-label="申请结束日期" value={submittedTo} onChange={value => { setSubmittedTo(value ?? ""); setPage(1); setSelected([]); }} style={{ width: 160 }} /></label>
      <Select aria-label="回写状态" placeholder="全部回写状态" allowClear value={deliveryStatus} options={Object.entries(deliveries).map(([value, label]) => ({ value, label }))} style={{ width: 160 }} onChange={value => { setDeliveryStatus(value); setPage(1); setSelected([]); }} />
      {options.data?.capabilities.can_assign && <Button disabled={!selected.length} onClick={() => setAssignOpen(true)}>批量分配HR{selected.length ? `（${selected.length}）` : ""}</Button>}
    </Space>
    {state.error && state.data && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重新加载</Button>} />}
    {options.error && <Alert type="error" title={options.error.message} action={<Button onClick={options.reload}>重新加载目录</Button>} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<RecruitmentRequest> rowKey="id" dataSource={state.data.items} scroll={{ x: 1000 }}
      rowSelection={options.data?.capabilities.can_assign ? { selectedRowKeys: selected.map(row => row.id), onChange: (_, rows) => setSelected(rows), getCheckboxProps: row => ({ disabled: !row.capabilities.can_assign }) } : undefined}
      pagination={{ current: page, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: value => { setPage(value); setSelected([]); } }}
      columns={[
        { title: "提报编号", render: (_, row) => <Button type="link" onClick={() => navigate(`/recruitment-requests/${row.id}`)}>#{row.id}</Button> },
        { title: "需求归属", dataIndex: "ownership_name" }, { title: "岗位", dataIndex: "position_name" },
        { title: "人数", dataIndex: "headcount" }, { title: "申请人", dataIndex: "applicant_name" },
        { title: "申请部门", dataIndex: "department_name" }, { title: "申请时间", dataIndex: "submitted_at", render: formatDateTime },
        { title: "优先级", render: (_, row) => row.form.priority },
        { title: "业务状态", dataIndex: "status", render: value => <Tag>{statuses[value] ?? value}</Tag> },
        { title: "对接HR", dataIndex: "hr_name", render: value => value || "待分配" },
        { title: "截止入项时间", dataIndex: "deadline" },
        { title: "操作", render: (_, row) => <Space><Button type="link" onClick={() => navigate(`/recruitment-requests/${row.id}`)}>{row.capabilities.can_review ? "审批" : row.capabilities.can_resubmit ? "修改重提" : "查看"}</Button>{row.capabilities.can_assign && <Button onClick={() => { setSelected([row]); setAssignOpen(true); }}>分配HR</Button>}</Space> },
        { title: "回写进度", render: (_, row) => row.deliveries.length ? deliveries[row.deliveries.at(-1)!.status] ?? row.deliveries.at(-1)!.status : "待触发" },
      ]} />}
    {assignOpen && <AssignmentDialog requests={selected} onClose={() => setAssignOpen(false)} onChanged={() => { state.reload(); setSelected([]); }} />}
  </Card>;
}
