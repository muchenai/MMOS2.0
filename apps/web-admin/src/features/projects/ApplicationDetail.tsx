import { ApprovalHistory } from "../todos/ApprovalProgress";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Popconfirm, Space, Typography } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import { api, ApiError, type Schema, type OptionKind, type Query } from "./api";
import { refreshTodos } from "../todos/api";
import { ApplicationBusinessFields } from "./ApplicationBusinessFields";
import { applicationBusinessValues, applicationRoleChanges, applicationRoleFields as personRoles } from "./applicationFieldDefinitions";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import "./application-detail.css";
import { SubprojectApplication } from "./SubprojectApplication";
import { PmoPmSelect } from "./PmoPmSelect";
import { UnifiedApplication } from "./UnifiedApplication";

type ApplicationFields = Omit<Schema["ApplicationUpdate"], "version">;

export function ApplicationDetail({ id, navigate, allowChildren = false, enableUnified = false }: { id: number; navigate: (path: string) => void; allowChildren?: boolean; enableUnified?: boolean }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.application(id, signal), [id]), { refreshOnPermissionsChanged: true });
  // The draft form remounts on refresh. Keep the outcome of its submission here.
  const mutation = useMutation(state.deny);
  if (!state.data) return <ResourceState error={state.error} reload={() => { mutation.reset(); state.reload(); }} />;
  const props = { application: state.data, navigate, reload: state.reload };
  if (state.data.initiation_source || (enableUnified && state.data.flow_revision === 7 && state.data.can_edit))
    return <UnifiedApplication {...props} key={state.data.version} deny={state.deny} allowChildren={allowChildren} pmo={state.data.initiation_entry === "PMO"} child={state.data.project_type === "SUBPROJECT"} />;
  return <div className="application-detail-page">
    <ApprovalHistory objectType="project_initiation_request" objectId={id}/>
    {state.data.project_type === "SUBPROJECT"
      ? <SubprojectApplication {...props} deny={state.deny} />
      : <OrdinaryApplicationDetail {...props} mutation={mutation} />}
  </div>;
}

function OrdinaryApplicationDetail({ application, navigate, reload, mutation }: { application: Schema["InitiationApplicationOut"]; navigate: (path: string) => void; reload: () => void; mutation: ReturnType<typeof useMutation> }) {
  const id = application.id;
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const loadPeople = useCallback((_kind: OptionKind, query: Query, signal: AbortSignal) => api.applicationPeople(id, query, signal), [id]);
  const [form] = Form.useForm<ApplicationFields>();
  const [withdrawMode, setWithdrawMode] = useState<"ordinary" | "force" | null>(null);
  const [withdrawReason, setWithdrawReason] = useState("");
  const snapshot = application.snapshot as Record<string, unknown>;
  const editable = application.can_edit;
  const canConfirmWithdrawal = withdrawMode === "ordinary" ? application.can_withdraw
    : withdrawMode === "force" && !application.can_withdraw && application.can_force_withdraw;
  const openWithdrawal = (mode: "ordinary" | "force") => { setWithdrawReason(""); setWithdrawMode(mode); };
  const changed = () => { refreshTodos(); reload(); };
  const initialValues = { ...Object.fromEntries(
    ["project_name", "customer_id", "company_id", "customer_type", "customer_poc_ids", "customer_pm_ids", "resource_bp_ids", "task_type",
      "start_date", "terminal", "security_level", "deputy_pm_id", "mentor_pm_id",
      "project_tag"].map((field) => [
      field, snapshot[field] ?? (field === "project_name" ? snapshot.name : undefined),
    ]),
  ), ...applicationBusinessValues(snapshot) } as ApplicationFields;
  if (application.can_assign_pm) initialValues.pm_id = application.responsible_pm_id;
  const save = ({ pm_id, ...values }: ApplicationFields) => {
    if (!active.current) return Promise.reject(new Error("权限已变更，请重新加载申请"));
    return api.updateApplication(id, {
      ...Object.fromEntries(Object.entries(values).filter(([key]) => !personRoles.some(role => role.name === key))),
      ...(application.can_assign_pm ? { pm_id } : {}),
      customer_type: values.customer_type || null,
      security_level: values.security_level || "",
      customer_id: values.customer_id ?? null,
      company_id: values.company_id ?? null,
      start_date: values.start_date || null,
      ...applicationRoleChanges(values, snapshot, name => form.isFieldTouched(name)),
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
          if (!active.current || (error instanceof ApiError && [401, 403, 404].includes(error.status))) throw error;
          reload();
          if (!editable) throw error;
          const reason = error instanceof Error ? error.message : "请求未完成，请重试。";
          throw new Error(`草稿已保存，${direct ? "直接立项" : "提交"}失败。${reason}`);
        }
      }, changed),
    ).catch(() => undefined);
  };
  return (
    <ObjectDetailPage
      title={String(snapshot.project_name ?? snapshot.name ?? "立项申请")}
      back={{ label: "返回立项申请", onClick: () => navigate("/applications") }}
      status={<EnumTag domain="application" value={application.status} />}
      description={`申请 #${application.id} · 来源需求 ${application.requirement_code || "—"}`}
      actions={<Space wrap>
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
        <Typography.Paragraph>撤回将结束申请、取消待办并保留历史。需求恢复可承接，已过截止时间则下架；再次立项需重新承接。</Typography.Paragraph>
        <Form.Item label={withdrawMode === "force" ? "强制撤回原因" : "撤回原因"} required>
          <Input.TextArea aria-label={withdrawMode === "force" ? "强制撤回原因" : "撤回原因"} value={withdrawReason} onChange={(event) => setWithdrawReason(event.target.value)} maxLength={1000} rows={3} showCount placeholder="请填写撤回原因" />
        </Form.Item>
      </Modal>
      <Descriptions className="application-summary" bordered size="small" column={{ xs: 1, sm: 2, lg: 3, xl: 4 }} items={[
        { key: "method", label: "立项方式", children: <EnumTag domain="initiationMethod" value={application.initiation_method} /> },
        { key: "application", label: "立项申请编号", children: application.id },
        { key: "requirement", label: "来源需求编号", children: <CodeValue value={application.requirement_code} /> },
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
        {editable && !application.can_submit && !application.can_direct_initiate && " 补齐后保存并继续。"}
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
          <Form.Item name="project_name" label="项目名称" rules={[{ required: true, whitespace: true, message: "请填写项目名称" }]}><Input /></Form.Item>
          <ApplicationBusinessFields applicationId={id} snapshot={snapshot} editable={editable} loadPeople={loadPeople} pending={mutation.pending} />
        </div>
        {editable && <Space wrap>
          {!application.can_submit && !application.can_direct_initiate && <Button type="primary" loading={mutation.pending}
            onClick={() => void form.validateFields().then(values => mutation.run(() => save(values), reload)).catch(() => undefined)}>保存并继续</Button>}
          <Button loading={mutation.pending} onClick={() => void mutation.run(
            () => save(form.getFieldsValue()), reload,
          )}>保存草稿</Button>
        </Space>}
      </Form>
    </ObjectDetailPage>
  );
}
