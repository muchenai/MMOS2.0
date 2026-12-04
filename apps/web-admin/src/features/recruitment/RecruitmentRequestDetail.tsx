import { useCallback, useRef, useState } from "react";
import { Alert, Button, Collapse, Descriptions, Empty, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Timeline } from "antd";
import { recruitmentApi, type RecruitmentBatch, type RecruitmentRequest } from "./api";
import { RecruitmentEditor } from "./RecruitmentEntry";
import { formFields } from "./fields";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { safeLink } from "../projects/fieldDefinitions";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { refreshTodos } from "../todos/api";
import { formatDateTime } from "../../shared/presentation/dateTime";

import { DetailPageHeader } from "@mmos/ui";
import { statuses, statusColors, deliveries, actions } from "./recruitmentLabels";
export function RecruitmentRequestDetail({ id, projectId, onChanged, onBack, inDialog = false }: { id: number; projectId?: number; onChanged?: () => void; onBack?: () => void; inDialog?: boolean }) {
  const state = useResource(useCallback((signal: AbortSignal) => recruitmentApi.detail(id, signal, projectId), [id, projectId]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true });
  const mutation = useMutation(state.deny);
  const [reject, setReject] = useState(false);
  const [editing, setEditing] = useState(false);
  const [assignment, setAssignment] = useState(false);
  const [form] = Form.useForm<{ reason: string }>();
  const command = useRef<{ content: string; key: string } | null>(null);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const request = state.data;
  const changed = () => { refreshTodos(); state.reload(); onChanged?.(); };
  const review = (decision: "APPROVED" | "REJECTED", reason = "") => {
    if (!request.capabilities.can_review) return;
    const content = JSON.stringify({ decision, reason, version: request.version });
    if (!command.current || command.current.content !== content) command.current = { content, key: createIdempotencyKey() };
    void mutation.run(() => recruitmentApi.review(id, { version: request.version, decision, reason, idempotency_key: command.current!.key }), () => { setReject(false); changed(); });
  };
  const status = <Tag color={statusColors[request.status]}>{statuses[request.status] ?? request.status}</Tag>;
  const controls = <Space wrap>
      {request.capabilities.can_review && <><Button type="primary" loading={mutation.pending} onClick={() => review("APPROVED")}>审批通过</Button><Button danger disabled={mutation.pending} onClick={() => setReject(true)}>驳回</Button></>}
      {request.capabilities.can_resubmit && <Button onClick={() => setEditing(true)}>修改并重提</Button>}
      {(request.capabilities.can_assign || request.capabilities.can_reassign) && <Button onClick={() => setAssignment(true)}>{request.capabilities.can_reassign ? "更换HR" : "分配HR"}</Button>}
      {request.capabilities.can_retry && <Button loading={mutation.pending} onClick={() => void mutation.run(() => recruitmentApi.retry(id), changed)}>重新同步飞书</Button>}
    </Space>;
  const summary = <>
    {state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重新加载</Button>} />}
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} action={<Button onClick={state.reload}>刷新状态</Button>} />}
    {request.rejection_reason && <Alert type="warning" showIcon title="驳回原因" description={request.rejection_reason} />}
    {request.end_reason && <Alert type="info" title="结束原因" description={`${valueLabels[request.end_reason] ?? request.end_reason} · ${formatDateTime(request.ended_at)}`} />}
    <section aria-label="招聘概况" className="requirement-focus">
      <div className="requirement-focus-heading">
        <Space wrap>
          {inDialog && <><strong>{request.position_name}</strong>{status}<span>第 {request.version} 版</span></>}
          {request.form.capability_direction && <Tag title="能力方向">{request.form.capability_direction}</Tag>}
          {request.form.priority && <Tag color="blue" title="申请优先级">{request.form.priority}</Tag>}
        </Space>
        {inDialog && controls}
      </div>
      <dl className="requirement-focus-facts">
        <div><dt>需求人数</dt><dd className="requirement-focus-headcount">{request.headcount} 人</dd></div>
        <div><dt>截止入项日期</dt><dd>{request.deadline || "—"}</dd></div>
        <div><dt>对接招聘HR</dt><dd>{request.hr_name || "待分配"}</dd></div>
      </dl>
      <section className="requirement-claim-strip" aria-label="申请信息">
        <h2>申请信息</h2>
        <Descriptions size="small" colon={false} column={{ xs: 1, sm: 2, xl: 4 }} items={[
          { key: "ownership", label: "需求归属", children: request.ownership_name },
          { key: "applicant", label: "申请人", children: request.applicant_name },
          { key: "department", label: "申请部门", children: request.department_name },
          { key: "submitted", label: "申请时间", children: formatDateTime(request.submitted_at) },
        ]} />
      </section>
    </section>
  </>;
  const items = [
      { key: "form", label: "招聘内容", children: <RecruitmentContent request={request} /> },
      { key: "history", label: "招聘进度", children: request.events.length ? <Timeline items={request.events.map(event => { const detailText = displayValue(event.details); return { key: event.id, content: <><strong>{actions[event.action] ?? event.action}</strong> · 第 {event.version} 版 · {event.actor_name || "系统"} · {formatDateTime(event.created_at)}{detailText && <div>{detailText}</div>}</> }; })} /> : <Empty description="暂无进度" /> },
      { key: "operations", label: "操作记录", children: <Collapse items={[{ key: "versions", label: "历次提交", children: request.revisions?.length ? <Collapse items={request.revisions.map(revision => ({
        key: revision.version,
        label: `第 ${revision.version} 版 · ${formatDateTime(revision.submitted_at)}`,
        children: <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={[
          ...(["applicant", "department", "position", "ownership", "work_locations", "test_reviewers"] as const).map(name => ({ key: name, label: ({ applicant: "申请人", department: "申请部门", position: "岗位", ownership: "需求归属", work_locations: "工作地点", test_reviewers: "测试题审核人" })[name], children: displayValue(revision.snapshot[name]) })),
          ...formFields.filter(([name]) => name !== "test_reviewer_ids").map(([name, label]) => ({ key: name, label, children: displayValue(recordValue(revision.snapshot.form, name)) })),
        ]} />,
      }))} /> : <Empty description="暂无提交记录" /> },
      { key: "delivery", label: "飞书同步记录", children: <><Descriptions items={[{ key: "external", label: "飞书需求编号", children: request.external_number || "—" }, { key: "record", label: "飞书记录ID", children: request.external_record_id || "—" }]} /><Table rowKey="id" pagination={false} dataSource={request.deliveries} columns={[
        { title: "操作", dataIndex: "operation" }, { title: "版本", dataIndex: "version" }, { title: "进度", dataIndex: "status", render: value => deliveries[value] ?? value },
        { title: "说明", dataIndex: "error_message" }, { title: "外部记录", dataIndex: "record_id" },
      ]} /></> },
    ]} /> },
  ];
  const tabs = <Tabs defaultActiveKey="form" destroyOnHidden={inDialog} items={items.map(item => ({
    ...item, children: inDialog
      ? <div className="project-recruitment-dialog__panel">{summary}<div className="requirement-tab-content">{item.children}</div></div>
      : <div className="requirement-tab-content">{item.children}</div>,
  }))} />;
  return <section className={inDialog ? "recruitment-detail" : "erp-workspace recruitment-detail"}>
    {inDialog ? tabs : <>
      <DetailPageHeader headingLevel={onBack ? 1 : 2} title={request.position_name || "招聘提报"} status={status}
        description={`招聘提报 #${id} · 第 ${request.version} 版`} actions={controls}
        back={onBack ? { label: "返回列表", onClick: onBack } : undefined} />
      {summary}
      <section className="requirement-detail-content" aria-label="招聘资料">{tabs}</section>
    </>}
    <Modal title="驳回招聘提报" open={reject} okText="确认驳回" cancelText="取消" confirmLoading={mutation.pending} onCancel={() => setReject(false)} onOk={() => { void form.validateFields().then(values => review("REJECTED", values.reason.trim())).catch(() => undefined); }}>
      <Form form={form} layout="vertical"><Form.Item name="reason" label="驳回原因" rules={[{ required: true, whitespace: true, message: "请填写驳回原因" }]}><Input.TextArea maxLength={1000} rows={4} /></Form.Item></Form>
    </Modal>
    <Modal title="修改并重提" open={editing} width={960} footer={null} destroyOnHidden onCancel={() => setEditing(false)}>{editing && <RecruitmentEditor projectId={projectId} request={request} onSaved={() => { setEditing(false); changed(); }} />}</Modal>
    {assignment && <AssignmentDialog requests={[request]} reassign={request.capabilities.can_reassign} onClose={() => setAssignment(false)} onChanged={changed} />}
  </section>;
}

function RecruitmentContent({ request }: { request: RecruitmentRequest }) {
  function fields(keys: readonly (typeof formFields)[number][0][]) {
    return <dl className="requirement-field-list">{formFields.filter(([key]) => keys.includes(key)).map(([key, label, kind]) => {
      const value = request.form[key];
      return <div key={key}><dt>{label}</dt><dd>{key === "test_reviewer_ids"
        ? displaySnapshot(request.snapshot, "test_reviewers", value)
        : kind === "url" && typeof value === "string" && safeLink(value)
          ? <a href={value} target="_blank" rel="noopener noreferrer">查看{label}</a>
          : displayValue(value)}</dd></div>;
    })}</dl>;
  }
  return <div className="requirement-brief">
    <section className="requirement-delivery-focus" aria-label="用工安排">
      <h2>用工安排</h2>
      <div className="requirement-capability-grid">
        <div><h3>工作地点</h3><p className="requirement-detail-prose">{displaySnapshot(request.snapshot, "work_locations", request.form.work_location_ids)}</p></div>
        <div><h3>最早入项时间</h3><p className="requirement-detail-prose">{displayValue(request.form.earliest_entry_date)}</p></div>
      </div>
      {fields(["project_overview", "employment_types"])}
    </section>
    <section><h2>人员要求</h2>{fields(["age", "currently_employed", "majors", "institution_levels", "keywords", "gender", "job_hopping", "education", "experience"])}</section>
    <section><h2>入项要求</h2>{fields(["byte_account", "confidentiality", "network_security", "workplace_details", "face_verification", "own_equipment", "remarks"])}</section>
    <section className="requirement-tools"><h2>笔试安排</h2>{fields(["written_test", "test_answer", "test_reviewer_ids"])}</section>
  </div>;
}

function recordValue(value: unknown, key: string): unknown {
  return value !== null && typeof value === "object" ? Reflect.get(value, key) : undefined;
}

const detailLabels: Record<string, string> = { decision: "审批结果", reason: "原因", before: "原HR", after: "新HR", delivery_id: "同步任务", previous_status: "结束前状态", name: "名称", id: "编号", record_id: "记录编号", source_status: "原记录状态", migration_note: "迁移说明" };
const valueLabels: Record<string, string> = { APPROVED: "通过", REJECTED: "驳回", DEADLINE: "截止日期到期", FINAL_ACCEPTANCE_INVOICED: "最终验收通过且开票完成", LEGACY_SOURCE_COMPLETED: "原记录已完成", LEGACY_REVIEWED_ENDED: "历史迁移已确认结束" };

function displayValue(value: unknown): string {
  if (value === undefined || value === null || value === "") return "—";
  if (Array.isArray(value)) return value.map(displayValue).join("、") || "—";
  if (typeof value === "object" && "name" in value && typeof value.name === "string") return value.name;
  if (typeof value === "object") return Object.entries(value).filter(([key]) => !["request_hash", "employee_no", "user_id", "actor_name"].includes(key)).map(([key, detail]) => `${detailLabels[key] ?? key} ${displayValue(detail)}`).join(" · ");
  return typeof value === "string" ? valueLabels[value] ?? statuses[value] ?? value : String(value);
}
function displaySnapshot(snapshot: { [key: string]: unknown }, key: string, fallback: unknown) { return displayValue(snapshot[key] ?? fallback); }

export function AssignmentDialog({ requests, reassign: initialReassign = false, onClose, onChanged }: { requests: RecruitmentRequest[]; reassign?: boolean; onClose: () => void; onChanged: () => void }) {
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
      <Form.Item name="hr_person_id" label="对接招聘HR" rules={[{ required: true, message: "请选择HR" }]}>
        <Select showSearch optionFilterProp="label" getPopupContainer={trigger => trigger.parentElement ?? document.body}
          options={options.data.hr_people.map(person => ({ value: person.id, label: person.name }))} />
      </Form.Item>
      {reassign && <Form.Item name="reason" label="更换原因" rules={[{ required: true, whitespace: true, message: "请填写更换原因" }]}><Input.TextArea maxLength={1000} /></Form.Item>}
    </Form>}
  </Modal>;
}
