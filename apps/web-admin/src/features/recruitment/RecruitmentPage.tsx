import { DateInput } from "@mmos/ui";
import { useCallback, useRef, useState } from "react";
import { Alert, Button, Card, Collapse, Descriptions, Empty, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Timeline, Typography } from "antd";
import { recruitmentApi, type RecruitmentBatch, type RecruitmentRequest } from "./api";
import { RecruitmentEditor, RecruitmentEntry } from "./RecruitmentEntry";
import { formFields } from "./fields";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { refreshTodos } from "../todos/api";
import { formatDateTime } from "../../shared/presentation/dateTime";

const statuses: Record<string, string> = { PENDING_REVIEW: "待审批", REJECTED: "已驳回", PENDING_ASSIGNMENT: "待分配", ACTIVE: "进行中", ENDED: "已结束" };
const deliveries: Record<string, string> = { WAITING: "待触发", PENDING: "待回写", RUNNING: "回写中", SUCCEEDED: "已回写", FAILED: "回写失败", UNKNOWN: "同步结果未确认", STOPPED: "已停止回写" };
const actions: Record<string, string> = { SUBMITTED: "提交", RESUBMITTED: "修改重提", APPROVED: "审批通过", REVIEWED: "审批", RETRY: "重试回写", REJECTED: "驳回", ASSIGNED: "分配HR", REASSIGNED: "更换HR", ENDED: "结束", IMPORTED: "历史导入" };

export default function RecruitmentPage({ path, navigate }: { path: string; navigate: (path: string) => void }) {
  const match = /^\/recruitment-requests\/(\d+)$/.exec(path);
  return match ? <RecruitmentDetail key={match[1]} id={Number(match[1])} navigate={navigate} /> : <RecruitmentList navigate={navigate} />;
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

function RecruitmentDetail({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => recruitmentApi.detail(id, signal), [id]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true });
  const mutation = useMutation(state.deny);
  const [reject, setReject] = useState(false);
  const [editing, setEditing] = useState(false);
  const [assignment, setAssignment] = useState(false);
  const [form] = Form.useForm<{ reason: string }>();
  const command = useRef<{ content: string; key: string } | null>(null);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const request = state.data;
  const changed = () => { refreshTodos(); state.reload(); };
  const review = (decision: "APPROVED" | "REJECTED", reason = "") => {
    if (!request.capabilities.can_review) return;
    const content = JSON.stringify({ decision, reason, version: request.version });
    if (!command.current || command.current.content !== content) command.current = { content, key: createIdempotencyKey() };
    void mutation.run(() => recruitmentApi.review(id, { version: request.version, decision, reason, idempotency_key: command.current!.key }), () => { setReject(false); changed(); });
  };
  return <Card title={`招聘提报 #${id}`} extra={<Button onClick={() => navigate("/recruitment-requests")}>返回列表</Button>}>
    <Space wrap style={{ marginBottom: 20 }}>
      <Tag color="blue">{statuses[request.status] ?? request.status}</Tag><Typography.Text type="secondary">第 {request.version} 版</Typography.Text>
      {request.capabilities.can_review && <><Button type="primary" loading={mutation.pending} onClick={() => review("APPROVED")}>审批通过</Button><Button danger disabled={mutation.pending} onClick={() => setReject(true)}>驳回</Button></>}
      {request.capabilities.can_resubmit && <Button onClick={() => setEditing(true)}>修改并重提</Button>}
      {(request.capabilities.can_assign || request.capabilities.can_reassign) && <Button onClick={() => setAssignment(true)}>{request.capabilities.can_reassign ? "更换HR" : "分配HR"}</Button>}
      {request.capabilities.can_retry && <Button loading={mutation.pending} onClick={() => void mutation.run(() => recruitmentApi.retry(id), changed)}>重试回写</Button>}
    </Space>
    {state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重新加载</Button>} />}
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} action={<Button onClick={state.reload}>刷新状态</Button>} />}
    {request.rejection_reason && <Alert type="warning" showIcon title="驳回原因" description={request.rejection_reason} />}
    {request.end_reason && <Alert type="info" title="结束原因" description={`${valueLabels[request.end_reason] ?? request.end_reason} · ${formatDateTime(request.ended_at)}`} />}
    <Descriptions column={{ xs: 1, md: 3 }} style={{ marginTop: 16 }} items={[
      { key: "applicant", label: "申请人", children: request.applicant_name }, { key: "department", label: "申请部门", children: request.department_name },
      { key: "ownership", label: "需求归属", children: request.ownership_name }, { key: "position", label: "岗位", children: request.position_name },
      { key: "hr", label: "对接招聘HR", children: request.hr_name || "待分配" }, { key: "submitted", label: "申请时间", children: formatDateTime(request.submitted_at) },
      { key: "external", label: "飞书需求编号", children: request.external_number || "—" }, { key: "record", label: "飞书记录ID", children: request.external_record_id || "—" },
    ]} />
    <Tabs items={[
      { key: "form", label: "提报内容", children: <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={[
        { key: "locations", label: "工作地点", children: displaySnapshot(request.snapshot, "work_locations", request.form.work_location_ids) },
        ...formFields.map(([name, label]) => ({ key: name, label, children: name === "test_reviewer_ids" ? displaySnapshot(request.snapshot, "test_reviewers", request.form[name]) : displayValue(request.form[name]) })),
      ]} /> },
      { key: "versions", label: "历次提交", children: request.revisions?.length ? <Collapse items={request.revisions.map(revision => ({
        key: revision.version,
        label: `第 ${revision.version} 版 · ${formatDateTime(revision.submitted_at)}`,
        children: <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={[
          ...(["applicant", "department", "position", "ownership", "work_locations", "test_reviewers"] as const).map(name => ({ key: name, label: ({ applicant: "申请人", department: "申请部门", position: "岗位", ownership: "需求归属", work_locations: "工作地点", test_reviewers: "测试题审核人" })[name], children: displayValue(revision.snapshot[name]) })),
          ...formFields.filter(([name]) => name !== "test_reviewer_ids").map(([name, label]) => ({ key: name, label, children: displayValue(recordValue(revision.snapshot.form, name)) })),
        ]} />,
      }))} /> : <Empty description="暂无历史提交快照" /> },
      { key: "history", label: "处理历史", children: request.events.length ? <Timeline items={request.events.map(event => ({ key: event.id, content: <><strong>{actions[event.action] ?? event.action}</strong> · 第 {event.version} 版 · {event.actor_name || "系统"} · {formatDateTime(event.created_at)}<div>{displayValue(event.details)}</div></> }))} /> : <Empty description="暂无处理历史" /> },
      { key: "delivery", label: "回写记录", children: <Table rowKey="id" pagination={false} dataSource={request.deliveries} columns={[
        { title: "操作", dataIndex: "operation" }, { title: "版本", dataIndex: "version" }, { title: "进度", dataIndex: "status", render: value => deliveries[value] ?? value },
        { title: "说明", dataIndex: "error_message" }, { title: "外部记录", dataIndex: "record_id" },
      ]} /> },
    ]} />
    <Modal title="驳回招聘提报" open={reject} okText="确认驳回" cancelText="取消" confirmLoading={mutation.pending} onCancel={() => setReject(false)} onOk={() => { void form.validateFields().then(values => review("REJECTED", values.reason.trim())).catch(() => undefined); }}>
      <Form form={form} layout="vertical"><Form.Item name="reason" label="驳回原因" rules={[{ required: true, whitespace: true, message: "请填写驳回原因" }]}><Input.TextArea maxLength={1000} rows={4} /></Form.Item></Form>
    </Modal>
    <Modal title="修改并重提" open={editing} width={960} footer={null} destroyOnHidden onCancel={() => setEditing(false)}>{editing && <RecruitmentEditor request={request} onSaved={() => { setEditing(false); changed(); }} />}</Modal>
    {assignment && <AssignmentDialog requests={[request]} reassign={request.capabilities.can_reassign} onClose={() => setAssignment(false)} onChanged={changed} />}
  </Card>;
}

function recordValue(value: unknown, key: string): unknown {
  return value !== null && typeof value === "object" ? Reflect.get(value, key) : undefined;
}

const detailLabels: Record<string, string> = { decision: "审批结果", reason: "原因", before: "原HR", after: "新HR", delivery_id: "回写任务", previous_status: "结束前状态", name: "名称", id: "编号" };
const valueLabels: Record<string, string> = { APPROVED: "通过", REJECTED: "驳回", DEADLINE: "截止日期到期", FINAL_ACCEPTANCE_INVOICED: "最终验收通过且开票完成", LEGACY_SOURCE_COMPLETED: "原记录已完成", LEGACY_REVIEWED_ENDED: "历史迁移已确认结束" };

function displayValue(value: unknown): string {
  if (value === undefined || value === null || value === "") return "—";
  if (Array.isArray(value)) return value.map(displayValue).join("、") || "—";
  if (typeof value === "object" && "name" in value && typeof value.name === "string") return value.name;
  if (typeof value === "object") return Object.entries(value).filter(([key]) => !["request_hash", "employee_no", "user_id"].includes(key)).map(([key, detail]) => `${detailLabels[key] ?? key} ${displayValue(detail)}`).join(" · ");
  return typeof value === "string" ? valueLabels[value] ?? statuses[value] ?? value : String(value);
}
function displaySnapshot(snapshot: { [key: string]: unknown }, key: string, fallback: unknown) { return displayValue(snapshot[key] ?? fallback); }

function AssignmentDialog({ requests, reassign: initialReassign = false, onClose, onChanged }: { requests: RecruitmentRequest[]; reassign?: boolean; onClose: () => void; onChanged: () => void }) {
  const options = useResource(useCallback((signal: AbortSignal) => recruitmentApi.options(signal), []), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(options.deny);
  const [form] = Form.useForm<{ hr_person_id: number; reason: string }>();
  const [reassign] = useState(initialReassign);
  const [batch, setBatch] = useState<RecruitmentBatch>();
  const attempt = useRef<{ content: string; key: string } | null>(null);
  return <Modal title={reassign ? "更换对接招聘HR" : "分配对接招聘HR"} open onCancel={onClose} footer={batch ? <Button onClick={onClose}>完成</Button> : undefined} okText="保存分配" cancelText="取消" confirmLoading={mutation.pending} onOk={() => {
    void form.validateFields().then(values => {
      const content = JSON.stringify({ ...values, items: requests.map(({ id, version }) => ({ id, version })) });
      if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: createIdempotencyKey() };
      const idempotency_key = attempt.current.key;
      void mutation.run(async () => reassign
        ? recruitmentApi.reassign(requests[0].id, { ...values, version: requests[0].version, assignment_version: requests[0].assignment_version, idempotency_key }).then(() => undefined)
        : recruitmentApi.assign({ hr_person_id: values.hr_person_id, items: requests.map(({ id, version }) => ({ id, version })), idempotency_key }), result => {
        onChanged();
        if (result) setBatch(result);
        else onClose();
      });
    }).catch(() => undefined);
  }}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    {batch ? <Table rowKey="id" pagination={false} dataSource={batch.results} columns={[{ title: "提报", dataIndex: "id" }, { title: "结果", render: (_, row) => row.success ? "分配成功" : row.error }]} /> : !options.data ? <ResourceState error={options.error} reload={options.reload} /> : <Form form={form} layout="vertical" disabled={mutation.pending}>
      <Form.Item name="hr_person_id" label="对接招聘HR" rules={[{ required: true, message: "请选择HR" }]}><Select showSearch optionFilterProp="label" options={options.data.hr_people.map(person => ({ value: person.id, label: person.name }))} /></Form.Item>
      {reassign && <Form.Item name="reason" label="更换原因" rules={[{ required: true, whitespace: true, message: "请填写更换原因" }]}><Input.TextArea maxLength={1000} /></Form.Item>}
    </Form>}
  </Modal>;
}
