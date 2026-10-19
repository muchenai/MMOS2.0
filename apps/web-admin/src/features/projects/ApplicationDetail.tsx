import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Popconfirm, Select, Space, Typography } from "antd";
import { securityOptions } from "./fieldDefinitions";
import { DateInput, ObjectDetailPage } from "@mmos/ui";
import { api, type Schema, type OptionKind, type Query } from "./api";
import { refreshTodos } from "../todos/api";
import { RemoteSelect } from "./RemoteSelect";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import "./application-detail.css";
import { SubprojectApplication } from "./SubprojectApplication";
import { PmoPmSelect } from "./PmoPmSelect";

type ApplicationFields = Omit<Schema["ApplicationUpdate"], "version">;

const textFields: { name: keyof ApplicationFields; label: string; required?: boolean }[] = [
  { name: "project_name", label: "项目名称", required: true },
  { name: "main_project_name", label: "主项目名称" },
  { name: "customer_manager", label: "客户经理" },
  { name: "task_type", label: "任务类型", required: true },
  { name: "terminal", label: "终端" },
  { name: "security_level", label: "密级" },
  { name: "project_tag", label: "项目标记" },
];

const personRoles = [
  { name: "pa_id", snapshot: "pa", label: "PA" },
  { name: "qa_lead_id", snapshot: "qa_lead", label: "QA 负责人" },
  { name: "deputy_pm_id", snapshot: "deputy_pm", label: "代理 PM" },
  { name: "mentor_pm_id", snapshot: "mentor_pm", label: "带教 PM" },
] as const;

export function ApplicationDetail({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.application(id, signal), [id]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (state.data.project_type === "SUBPROJECT") return <SubprojectApplication application={state.data} navigate={navigate} reload={state.reload} deny={state.deny} />;
  return <OrdinaryApplicationDetail application={state.data} navigate={navigate} reload={state.reload} deny={state.deny} />;
}

function OrdinaryApplicationDetail({ application, navigate, reload, deny }: { application: Schema["InitiationApplicationOut"]; navigate: (path: string) => void; reload: () => void; deny: (error: Error) => void }) {
  const id = application.id;
  const state = { reload, deny };
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const loadPeople = useCallback((_kind: OptionKind, query: Query, signal: AbortSignal) => api.applicationPeople(id, query, signal), [id]);
  const mutation = useMutation(state.deny);
  const [form] = Form.useForm<ApplicationFields>();
  const [withdrawMode, setWithdrawMode] = useState<"ordinary" | "force" | null>(null);
  const [withdrawReason, setWithdrawReason] = useState("");
  const snapshot = application.snapshot as Record<string, unknown>;
  const editable = application.can_edit;
  const canConfirmWithdrawal = withdrawMode === "ordinary" ? application.can_withdraw
    : withdrawMode === "force" && !application.can_withdraw && application.can_force_withdraw;
  const openWithdrawal = (mode: "ordinary" | "force") => { setWithdrawReason(""); setWithdrawMode(mode); };
  const changed = () => { refreshTodos(); state.reload(); };
  const initialValues = Object.fromEntries(
    ["project_name", "main_project_name", "customer_id", "customer_manager", "task_type",
      "start_date", "terminal", "security_level", "pa_id", "qa_lead_id", "deputy_pm_id", "mentor_pm_id",
      "project_tag"].map((field) => [
      field, snapshot[field] ?? (field === "project_name" ? snapshot.name : undefined),
    ]),
  ) as ApplicationFields;
  if (application.can_assign_pm) initialValues.pm_id = application.responsible_pm_id;
  const save = ({ pm_id, ...values }: ApplicationFields) => {
    if (!active.current) return Promise.reject(new Error("权限已变更，请重新加载申请"));
    return api.updateApplication(id, {
      ...values,
      ...(application.can_assign_pm ? { pm_id } : {}),
      security_level: values.security_level || "",
      customer_id: values.customer_id ?? null,
      start_date: values.start_date || null,
      ...Object.fromEntries(personRoles
        .filter(({ name }) => values[name] !== undefined || snapshot[name] != null || form.isFieldTouched(name))
        .map(({ name }) => [name, values[name] ?? null])),
      version: application.version,
    });
  };
  const submit = (direct = false) => {
    void (editable ? form.validateFields() : Promise.resolve(initialValues)).then((values) =>
      mutation.run(async () => {
        const saved = editable ? await save(values) : application;
        if (!active.current) throw new Error("权限已变更，请重新加载申请");
        if (direct ? !saved.can_direct_initiate : !saved.can_submit) return saved;
        try {
          return direct ? await api.directInitiate(id, saved.version) : await api.submitApplication(id, saved.version);
        } catch (error) {
          state.reload();
          throw error;
        }
      }, changed),
    ).catch(() => undefined);
  };
  return (
    <ObjectDetailPage
      title={String(snapshot.project_name ?? snapshot.name ?? "立项申请")}
      description={`申请 #${application.id} · 来源需求 #${application.requirement_id}`}
      actions={<Space wrap>
        <Button onClick={() => navigate("/applications")}>返回立项申请</Button>
        {application.can_direct_initiate && <Popconfirm title="确认直接立项？" description="按当前申请资料创建项目，记录本次直接立项依据。" onConfirm={() => submit(true)} okText="确认立项" cancelText="取消"><Button type="primary" loading={mutation.pending}>确认立项</Button></Popconfirm>}
        {application.initiation_entry !== "PMO" && application.can_submit && <Button type={application.can_direct_initiate ? "default" : "primary"} loading={mutation.pending} onClick={() => submit()}>提交审核</Button>}
        {application.can_convert_to_direct && <Popconfirm title="转为直接立项？" description="将取消当前审核待办，并按已提交资料直接创建项目。" onConfirm={() => mutation.run(() => api.directInitiate(id, application.version), changed)} okText="确认转换" cancelText="取消"><Button type="primary" loading={mutation.pending}>转为直接立项</Button></Popconfirm>}
        {(application.can_approve || application.can_return) && application.todo_id && <Button onClick={() => navigate(`/todos/${application.todo_id}`)}>前往待办处理</Button>}
        {application.can_withdraw && <Button danger disabled={mutation.pending} onClick={() => openWithdrawal("ordinary")}>撤回申请</Button>}
        {!application.can_withdraw && application.can_force_withdraw && <Button danger disabled={mutation.pending} onClick={() => openWithdrawal("force")}>强制撤回申请</Button>}
      </Space>}
    >
      <Modal open={withdrawMode !== null} title={withdrawMode === "force" ? "强制撤回申请" : "撤回申请"} onCancel={() => { setWithdrawMode(null); setWithdrawReason(""); }} okText="确认撤回" cancelText="取消撤回" closable={!mutation.pending} mask={{ closable: !mutation.pending }} cancelButtonProps={{ disabled: mutation.pending }} okButtonProps={{ danger: true, disabled: !canConfirmWithdrawal || !withdrawReason.trim(), loading: mutation.pending }} onOk={() => {
        if (!canConfirmWithdrawal || !withdrawReason.trim() || mutation.pending) return;
        const withdraw = withdrawMode === "force" ? api.forceWithdrawApplication : api.withdrawApplication;
        void mutation.run(() => withdraw(id, application.version, withdrawReason.trim()), () => { setWithdrawMode(null); setWithdrawReason(""); changed(); });
      }}>
        <Typography.Paragraph>撤回后申请将结束，审核待办取消，来源需求恢复为可承接。如需再次立项，请重新承接需求。</Typography.Paragraph>
        <Form.Item label={withdrawMode === "force" ? "强制撤回原因" : "撤回原因"} required>
          <Input.TextArea aria-label={withdrawMode === "force" ? "强制撤回原因" : "撤回原因"} value={withdrawReason} onChange={(event) => setWithdrawReason(event.target.value)} maxLength={1000} rows={3} showCount placeholder="请填写撤回原因" />
        </Form.Item>
      </Modal>
      <Descriptions className="application-summary" bordered size="small" column={{ xs: 1, sm: 2, lg: 3, xl: 4 }} items={[
        { key: "status", label: "申请状态", children: <EnumTag domain="application" value={application.status} /> },
        { key: "method", label: "立项方式", children: <EnumTag domain="initiationMethod" value={application.initiation_method} /> },
        { key: "application", label: "立项申请编号", children: application.id },
        { key: "requirement", label: "来源需求编号", children: application.requirement_id },
        { key: "project", label: "项目编号", children: application.project_code ? <CodeValue value={application.project_code} /> : "立项后自动生成" },
        { key: "project-id", label: "项目 ID", children: application.project_id ?? "立项后自动生成" },
        { key: "pm", label: "PM", children: String(snapshot.pm_name ?? "姓名未维护") },
        { key: "initiator", label: "发起人", children: application.initiator_name || "—" },
        { key: "project-status", label: "项目状态", children: application.project_status ? <EnumTag domain="project" value={application.project_status} /> : <Typography.Text type="secondary">立项申请中</Typography.Text> },
      ]} />
      {typeof application.review?.reason === "string" && application.review.reason &&
        <Alert type="info" title={`审核意见：${application.review.reason}`} />}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Typography.Paragraph type="secondary" className="application-form-hint">
        从需求带入的字段可在申请中调整；调整不会修改原需求。带 * 的字段在提交时必填。
        {editable && !application.can_submit && !application.can_direct_initiate && " 补齐后点击“保存并继续”，系统将根据资料和权限显示可用的立项操作。"}
      </Typography.Paragraph>
      <Form<ApplicationFields>
        className="application-detail-form"
        key={`${application.id}-${application.version}`}
        form={form}
        layout="vertical"
        initialValues={initialValues}
        disabled={!editable || mutation.pending}
      >
        <div className="application-fields-grid">
          {editable && application.can_assign_pm && <Form.Item name="pm_id" label="项目 PM" rules={[{ required: true, message: "请选择项目 PM" }]}><PmoPmSelect initialLabel={String(snapshot.pm_name ?? "")} disabled={mutation.pending} /></Form.Item>}
          {textFields.slice(0, 2).map(({ name, label, required }) => (
            <Form.Item key={name} name={name} label={label} rules={required ? [{ required: true, whitespace: true, message: `请填写${label}` }] : undefined}><Input /></Form.Item>
          ))}
          {editable ? <Form.Item name="customer_id" label="客户" rules={[{ required: true, message: "请选择客户" }]}>
            <RemoteSelect kind="customers" initialLabel={String(snapshot.customer_name ?? "")} disabled={mutation.pending} />
          </Form.Item> : <Form.Item label="客户"><Input value={String(snapshot.customer_name ?? (snapshot.customer_id ? `客户 #${snapshot.customer_id}` : "—"))} disabled /></Form.Item>}
          {textFields.slice(2, 4).map(({ name, label, required }) => (
            <Form.Item key={name} name={name} label={label} rules={required ? [{ required: true, whitespace: true, message: `请填写${label}` }] : undefined}><Input /></Form.Item>
          ))}
          <Form.Item name="start_date" label="起始日期"
            rules={[{ required: true, message: "请选择起始日期" }]}
          >
            <DateInput className="application-start-date" placeholder="请选择起始日期" allowClear showNow />
          </Form.Item>
          {textFields.slice(4, 6).map(({ name, label, required }) => (
            <Form.Item key={name} name={name} label={label} rules={name === "security_level" ? [{ validator: (_, value) => !value || securityOptions.some((option) => option.value === value) ? Promise.resolve() : Promise.reject(new Error("请选择 L1、L2、L3 或 L4")) }] : required ? [{ required: true, whitespace: true }] : undefined}>{name === "security_level" ? <Select allowClear options={securityOptions} placeholder="请选择密级" /> : <Input />}</Form.Item>
          ))}
          {personRoles.map(({ name, snapshot: field, label }) => (
            <Form.Item key={name} name={editable ? name : undefined} label={label} extra={editable && !snapshot[name] && snapshot[field] ? `历史记录：${String(snapshot[field])}（尚未关联人员，请重新选择）` : undefined}>
              {editable ? <RemoteSelect kind="people" loadOptions={loadPeople} initialLabel={snapshot[name] ? `${String(snapshot[field] ?? "姓名未维护")} · ${String(snapshot[`${field}_employee_no`] ?? "")}` : undefined} /> : <Input readOnly value={String(snapshot[field] ?? "—")} />}
            </Form.Item>
          ))}
          <Form.Item name="project_tag" label="项目标记"><Input /></Form.Item>
        </div>
        {editable && <Space wrap>
          {!application.can_submit && !application.can_direct_initiate && <Button type="primary" loading={mutation.pending}
            onClick={() => void form.validateFields().then(values => mutation.run(() => save(values), state.reload)).catch(() => undefined)}>保存并继续</Button>}
          <Button loading={mutation.pending} onClick={() => void mutation.run(
            () => save(form.getFieldsValue()), state.reload,
          )}>保存草稿</Button>
        </Space>}
      </Form>
    </ObjectDetailPage>
  );
}
