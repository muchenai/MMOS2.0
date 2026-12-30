import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Collapse, Descriptions, Form, Input, Modal, Popconfirm, Select, Space, Table, Typography } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import { ApiError, api, type Schema, type OptionKind, type Query } from "./api";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { RemoteSelect } from "./RemoteSelect";
import { PmoPmSelect } from "./PmoPmSelect";
import { SubprojectInheritance } from "./SubprojectInheritance";
import { ApplicationBusinessFields } from "./ApplicationBusinessFields";
import { applicationBusinessNames, applicationBusinessValues, applicationRoleChanges, applicationRoleFields } from "./applicationFieldDefinitions";
import { customerContactRoles } from "./customerContactDefinitions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { refreshTodos } from "../todos/api";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useReturnOrigin } from "../../shared/navigation/pilotNavigation";
import "./application-detail.css";
import { QuotationPolicyNotice } from "../approval-routing/QuotationPolicyNotice";

type Application = Schema["InitiationApplicationOut"];
type Preview = Schema["SubprojectInheritanceOut"];
type Fields = Schema["SubprojectProjectFields"] & { project_name?: string; pricing_method?: Schema["PricingMethod"]; unit_price?: string; pm_id?: number; quote_confirmed?: boolean };
const pricing = ["包时", "包天", "包月", "计件"] as const;
const projectNameMaxLength = 200;
function savedPreview(application?: Application): Preview | undefined {
  if (!application?.parent_id || application.parent_version == null) return;
  const saved = application.inheritance_snapshot;
  return { flow_revision: application.flow_revision, parent_id: application.parent_id, parent_version: application.parent_version, inheritance_token: String(saved.inheritance_token ?? ""), snapshot: (saved.snapshot ?? {}) as Record<string, unknown> };
}

export function SubprojectCreate({ parentId, navigate }: { parentId?: number; navigate: (path: string) => void; pmo?: boolean }) {
  const authority = useResource(useCallback((signal: AbortSignal) => api.capabilities(signal), []), { refreshOnPermissionsChanged: true });
  if (!authority.data) return <ResourceState error={authority.error} reload={authority.reload} />;
  if (!authority.data.operations?.["annotation.create_subproject"] || ((authority.data.flow_revision ?? 1) < 7 && !authority.data.operations?.["annotation.assign_application_pm"])) return <Alert type="error" title="当前无权发起子项目立项" />;
  return <SubprojectApplication parentId={parentId} navigate={navigate} deny={authority.deny} flowRevision={authority.data.flow_revision} pmo={authority.data.operations?.["annotation.assign_application_pm"] === true} />;
}

export function SubprojectApplication({ application, parentId, navigate, reload, deny, pmo = false, flowRevision = 1 }: { application?: Application; parentId?: number; navigate: (path: string) => void; reload?: () => void; deny: (error: Error) => void; pmo?: boolean; flowRevision?: number }) {
  const [current, setCurrent] = useState(application);
  const [parent, setParent] = useState(application?.parent_id ?? parentId);
  const [preview, setPreview] = useState<Preview | undefined>(() => savedPreview(application));
  const [withdrawOpen, setWithdrawOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [pendingParent, setPendingParent] = useState<number | null>();
  const [customerChanged, setCustomerChanged] = useState(false);
  const [fieldSnapshot, setFieldSnapshot] = useState<Record<string, unknown>>(application?.snapshot ?? {});
  const [form] = Form.useForm<Fields>();
  const customerId = Form.useWatch("customer_id", form) as number | undefined;
  const hydratedParent = useRef(application?.parent_id ?? undefined);
  const attempt = useRef(new Map<string, { content: string; key: string }>());
  const lastSaved = useRef<{ content: string; application: Application } | undefined>(undefined);
  const mutation = useMutation(deny);
  const submitting = useRef(false);
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const fixed = application?.entry_source === "PROJECT_DETAIL" || parentId !== undefined;
  const editable = current ? current.can_edit : true;
  const canViewQuotation = current?.can_view_quotation !== false;
  const direct = current ? current.can_direct_initiate : false;
  const revision7 = (current?.flow_revision ?? flowRevision) >= 7;
  const actionLabel = revision7 ? (current?.initiation_entry === "PMO" || (!current && pmo) ? "确认立项" : "发起立项申请") : !current && pmo ? "提交立项及报价" : current?.submission_policy || current?.initiation_entry === "PMO" || current?.can_assign_pm || direct ? direct ? "确认立项并生效报价" : "提交立项及报价审核" : "发起立项申请";
  const pmoEntry = current ? current.initiation_entry === "PMO" || current.can_assign_pm || current.can_direct_initiate || current.can_convert_to_direct : pmo;
  const canAssignPm = editable && (current ? current.can_assign_pm : pmo);
  const parentState = useResource(useCallback((signal: AbortSignal) => parent && editable ? api.subprojectInheritance(parent, signal) : Promise.resolve(undefined), [parent, editable]), { refreshOnPermissionsChanged: true });
  const loadParents = useCallback(async (_kind: OptionKind, query: Query, signal: AbortSignal) => {
    const page = await api.subprojectParents(query, signal);
    return { count: page.count, items: page.items.map(row => ({ id: row.id, label: `${row.project_code} · ${row.project_name} · ${row.pm_name}` })) };
  }, []);
  const displayed = preview?.parent_id === parent ? preview : parentState.data?.parent_id === parent ? parentState.data : undefined;
  const parentName = parentState.data && parentState.data.parent_id === parent
    ? parentState.data.snapshot.main_project_name
    : current && current.parent_id === parent ? current.parent_name : undefined;
  const stale = displayed && parentState.data && displayed.inheritance_token !== parentState.data.inheritance_token;
  const needsQuoteConfirmation = Boolean(customerId && (customerChanged || current?.requires_quotation_confirmation || customerId !== displayed?.snapshot.customer_id));
  const loadPeople = useCallback((_kind: OptionKind, query: Query, signal: AbortSignal) => api.subprojectFieldOptions("people", query, signal), []);
  const loadCustomers = useCallback((_kind: OptionKind, query: Query, signal: AbortSignal) => api.subprojectFieldOptions("customers", query, signal), []);
  useEffect(() => {
    if (!displayed || displayed.parent_id === hydratedParent.current) return;
    const existing = form.getFieldsValue();
    const hasQuote = Boolean(existing.pricing_method || existing.unit_price);
    form.setFieldsValue({
      ...applicationBusinessValues(displayed.snapshot),
      company_id: null, customer_type: null, customer_poc_ids: [], customer_pm_ids: [], resource_bp_ids: [],
      ...(canAssignPm ? { pm_id: displayed.default_pm_id ?? undefined } : {}),
      ...(!hasQuote && (!revision7 || pmoEntry) && displayed.quotation ? { pricing_method: displayed.quotation.pricing_method ?? undefined, unit_price: displayed.quotation.unit_price == null ? "" : String(displayed.quotation.unit_price) } : {}),
      quote_confirmed: false,
    });
    setCustomerChanged(hasQuote && existing.customer_id !== displayed.snapshot.customer_id);
    setFieldSnapshot(displayed.snapshot);
    hydratedParent.current = displayed.parent_id;
  }, [displayed, form, canAssignPm, revision7, pmoEntry]);
  const changeParent = (value: number | undefined) => {
    setParent(value); setPreview(undefined); hydratedParent.current = undefined;
    if (!value) form.setFieldsValue(applicationBusinessValues({}));
  };
  const keyFor = (action: string, payload: unknown) => {
    const content = JSON.stringify(payload);
    if (attempt.current.get(action)?.content !== content) attempt.current.set(action, { content, key: createIdempotencyKey() });
    return attempt.current.get(action)!.key;
  };
  const save = async () => {
    if (!active.current) throw new Error("权限已变更，请重新加载申请");
    if (!displayed || !parent) throw new Error("请先选择主项目并加载继承资料");
    const fields = form.getFieldsValue();
    if (canAssignPm && !fields.pm_id) throw new Error("请选择项目 PM");
    const roleNames: readonly string[] = applicationRoleFields.map(role => role.name);
    const contactNames: readonly string[] = customerContactRoles.map(role => role.name);
    const projectFields: Schema["SubprojectProjectFields"] = { ...Object.fromEntries(applicationBusinessNames
      .filter(name => !roleNames.includes(name))
      .map(name => [name, contactNames.includes(name) ? (Array.isArray(fields[name]) ? fields[name] : []) : (fields[name] ?? null)])), ...applicationRoleChanges(fields, fieldSnapshot, name => form.isFieldTouched(name)) };
    const payload = { initiation_entry: pmoEntry ? "PMO" as const : "PM" as const, ...(canAssignPm ? { pm_id: fields.pm_id } : {}), application_id: current?.id, version: current?.version ?? 0, parent_id: parent, parent_version: displayed.parent_version, inheritance_token: displayed.inheritance_token, entry_source: current?.entry_source ?? (fixed ? "PROJECT_DETAIL" : "CREATE"), entry_parent_id: current?.entry_parent_id ?? (fixed ? parentId : null), project_name: fields.project_name?.trim() || null, project_fields: projectFields, quotation_customer_id: !needsQuoteConfirmation || fields.quote_confirmed ? fields.customer_id ?? null : null, quotation: revision7 && (!pmoEntry || !fields.pricing_method && !fields.unit_price?.trim()) ? null : { currency: "CNY" as const, pricing_method: fields.pricing_method ?? null, unit_price: fields.unit_price?.trim() || null } };
    const content = JSON.stringify({ ...payload, application_id: undefined, version: undefined });
    if (lastSaved.current?.content === content) return lastSaved.current.application;
    const saved = await api.saveSubproject({ ...payload, idempotency_key: keyFor("save", payload) }).catch(error => { if (error instanceof ApiError && error.status === 409) parentState.reload(); throw error; });
    lastSaved.current = { content, application: saved };
    setCurrent(saved); setPreview(savedPreview(saved)); setFieldSnapshot(saved.snapshot);
    return saved;
  };
  const changed = (saved: Application) => { refreshTodos(); if (saved.status === "APPROVED" && saved.project_id) { navigate(`/projects/${saved.project_id}`); return; } if (!application) navigate(`/applications/${saved.id}`); else { setCurrent(saved); reload?.(); } };
  const submit = async () => {
    if (submitting.current || mutation.pending) return;
    submitting.current = true;
    try {
      await form.validateFields();
      await mutation.run(async () => {
        const saved = editable ? await save() : current!;
        if (!active.current) throw new Error("权限已变更，请重新加载申请");
        if (!saved.can_direct_initiate && !saved.can_submit)
          throw new Error("资料已保存，尚未提交；请检查资料和提交权限后重试。");
        const payload = { version: saved.version };
        const savedDirect = saved.can_direct_initiate;
        const action = savedDirect ? api.directInitiateSubproject : api.submitSubproject;
        const result = await action(saved.id, { ...payload, idempotency_key: keyFor(savedDirect ? "direct" : "submit", { id: saved.id, ...payload }) }).catch(error => { if (error instanceof ApiError && error.status === 409) parentState.reload(); throw error; });
        const approved = result.status === "APPROVED" && Boolean(result.project_id);
        if (savedDirect ? !approved : result.status !== "SUBMITTED" && !approved)
          throw new Error("未取得立项操作成功结果，请重试或查看申请状态。");
        return result;
      }, changed);
    } catch (error) {
      const field = (error as { errorFields?: { name: (string | number)[] }[] })?.errorFields?.[0];
      if (field) form.scrollToField(field.name, { block: "center" });
    } finally {
      submitting.current = false;
    }
  };
  const records = [
    ...(current?.review_history ?? []).map(row => ({ ...row, action: row.decision === "APPROVED" ? "审核通过" : "已退回", time: row.decided_at, actor: row.reviewer_name })),
    ...(current?.withdrawal_history ?? []).map(row => ({ ...row, action: "已撤回", time: row.at, actor: current?.snapshot.pm_name })),
  ];
  const parentOrigin = useReturnOrigin(parentId !== undefined ? `subproject-parent:${parentId}` : null);
  const backTarget =
    parentId !== undefined &&
    parentOrigin &&
    (parentOrigin.pathname === `/projects/${parentId}` ||
      parentOrigin.pathname.startsWith(`/projects/${parentId}/`))
      ? { label: "返回项目详情", path: parentOrigin.path }
      : { label: "返回立项申请", path: "/applications" };
  return <ObjectDetailPage title="子项目立项" back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }} status={current && <EnumTag domain="application" value={current.status} />} description={revision7 ? (pmoEntry ? "指定项目 PM 后确认立项；最终报价可稍后补充" : undefined) : current ? `申请 #${current.id} · 立项及初始报价` : undefined} actions={<Space wrap>
    {(editable || current?.can_direct_initiate || current?.can_submit) && <Button type="primary" disabled={mutation.pending || !displayed || Boolean(stale) || parentState.loading} loading={mutation.pending} onClick={() => void submit()}>{actionLabel}</Button>}
    {current?.can_convert_to_direct && <Popconfirm title="转为直接立项？" description="将取消原待办，并按当前 PM、资料及报价创建子项目。" okText="确认转换" cancelText="取消" onConfirm={() => { const payload = { version: current.version }; return mutation.run(() => api.directInitiateSubproject(current.id, { ...payload, idempotency_key: keyFor("direct", { id: current.id, ...payload }) }), changed); }}><Button type="primary" loading={mutation.pending}>转为直接立项</Button></Popconfirm>}
    {current?.can_withdraw && <Button danger disabled={mutation.pending} onClick={() => { setReason(""); setWithdrawOpen(true); }}>撤回申请</Button>}
    {current?.todo_id && <Button onClick={() => navigate(`/todos/${current.todo_id}`)}>查看审核待办</Button>}
    {current?.project_id && <Button type="primary" onClick={() => navigate(`/projects/${current.project_id}`)}>查看项目</Button>}
  </Space>}>
    {current && <Descriptions size="small" items={[{ key: "type", label: "立项类型", children: "子项目立项" }]} />}
    <QuotationPolicyNotice policy={current?.quotation_policy ?? current?.submission_policy} frozen={Boolean(current?.quotation_policy)} />
    {mutation.error && <Alert type="error" showIcon title={pmoEntry ? "立项操作未完成" : "申请操作未完成"} description={mutation.error.message} />}
    {parentState.error && <Alert type="error" showIcon title={parentState.error.message} action={<Button onClick={parentState.reload}>重试加载主项目</Button>} />}
    {stale && <Alert type="warning" showIcon title="主项目资料已变更，请刷新继承资料后保存或提交。" action={<Button disabled={mutation.pending || !editable} onClick={() => setPreview(parentState.data)}>刷新继承资料</Button>} />}
    {Boolean(current?.review?.reason) && <Alert type="info" title={`审核意见：${String(current?.review?.reason)}`} />}
    <Form form={form} className="application-detail-form subproject-form" layout="vertical" disabled={!editable || mutation.pending || Boolean(parent && !displayed)} initialValues={{ ...applicationBusinessValues(current?.snapshot ?? {}), pm_id: current?.responsible_pm_id, project_name: current?.snapshot.project_name ?? "", pricing_method: current?.quotation?.pricing_method ?? undefined, unit_price: current?.quotation?.unit_price == null ? "" : String(current.quotation.unit_price), quote_confirmed: Boolean(current?.quotation_customer_id && current.quotation_customer_id === current.snapshot.customer_id) }} onValuesChange={changed => {
      if (Object.hasOwn(changed, "customer_id")) { setCustomerChanged(true); form.setFieldValue("quote_confirmed", false); }
    }}>
      <Typography.Title level={4}>基础信息</Typography.Title>
      <Form.Item label="主项目" htmlFor="subproject-parent" required>
        {fixed || !editable ? <Input aria-label="固定主项目" readOnly disabled value={String(parentName ?? "加载中…")} /> : <RemoteSelect id="subproject-parent" paginated kind="parents" value={parent ?? undefined} onChange={value => { if (parent && value !== parent) setPendingParent(value ?? null); else changeParent(value); }} initialLabel={String(parentName ?? "")} loadOptions={loadParents} disabled={mutation.pending} />}
      </Form.Item>
      <Typography.Paragraph type="secondary">修改仅影响子项目，保存后不随主项目变化。</Typography.Paragraph>
      <div className="application-fields-grid">
        <Form.Item name="project_name" label="子项目名称" rules={[{ required: true, whitespace: true, message: "请填写子项目名称" }, { max: projectNameMaxLength, message: "子项目名称最多 200 字" }]}><Input maxLength={projectNameMaxLength} /></Form.Item>
        <Form.Item label="发起人"><Input aria-label="发起人" readOnly disabled value={current?.initiator_name || (pmoEntry ? "当前 PMO（本人）" : String(current?.snapshot.pm_name ?? "当前发起人（本人）"))} /></Form.Item>
        {canAssignPm ? <Form.Item name="pm_id" label="项目 PM" rules={[{ required: true, message: "请选择项目 PM" }]}><PmoPmSelect initialLabel={String(current?.snapshot.pm_name ?? fieldSnapshot.pm_name ?? "")} disabled={mutation.pending} /></Form.Item> : <Form.Item label="子项目 PM"><Input aria-label="子项目 PM" readOnly disabled value={String(current?.snapshot.pm_name ?? "当前发起人（本人）")} /></Form.Item>}
        <ApplicationBusinessFields applicationId={current?.id} snapshot={fieldSnapshot} editable={editable} pending={mutation.pending} loadPeople={loadPeople} loadCustomers={loadCustomers} required={!current || current.requires_business_fields} tagMaxLength={1000} />
      </div>
      {(!revision7 || pmoEntry) && <>
      <Typography.Title level={4}>子项目报价</Typography.Title>
      {!canViewQuotation ? <Alert type="info" title="当前无权查看此申请的报价" /> : <>
      <Typography.Paragraph type="secondary">子项目报价独立确认，不复制主项目票款记录。</Typography.Paragraph>
      <div className="subproject-fields-grid">
        <Form.Item name="pricing_method" label="计价方式" dependencies={["unit_price"]} rules={[{ validator: (_, value) => value || revision7 && !form.getFieldValue("unit_price") ? Promise.resolve() : Promise.reject(new Error("请选择计价方式")) }]}><Select allowClear options={pricing.map(value => ({ value, label: value }))} /></Form.Item>
        <Form.Item name="unit_price" label="单价（CNY）" dependencies={["pricing_method"]} rules={[{ validator: (_, value: string | undefined) => revision7 && !value?.trim() && !form.getFieldValue("pricing_method") || value && /^(?:0|[1-9]\d{0,11})(?:\.\d{1,6})?$/.test(value.trim()) && Number(value) > 0 ? Promise.resolve() : Promise.reject(new Error("请填写正数单价，最多 12 位整数、6 位小数")) }]}><Input inputMode="decimal" placeholder="填写新的子项目报价" /></Form.Item>
      </div>
      {needsQuoteConfirmation && editable && <Form.Item name="quote_confirmed" valuePropName="checked" rules={[{ validator: (_, value) => value || revision7 && !form.getFieldValue("pricing_method") && !form.getFieldValue("unit_price") ? Promise.resolve() : Promise.reject(new Error("请确认子项目报价适用于当前客户")) }]}><Checkbox>已确认此报价适用于当前选择的客户</Checkbox></Form.Item>}
      </>}
      </>}
      {current?.quotation_policy && current.submission_policy?.blocked_reason && current.submission_policy.blocked_reason !== current.quotation_policy.blocked_reason && <Alert type="warning" title={current.submission_policy.blocked_reason} />}
      <Typography.Paragraph type="secondary">填写完整后一次提交，系统自动保存资料。{revision7 ? (pmoEntry ? "无报价时待报价，确认初始报价后待启动；签单由 PMO 后续维护。" : "审批通过后项目待报价，最终报价由 PMO 确认。") : direct ? "确认后同时创建子项目并生效初始报价。" : "需审批时，通过后同时创建项目与报价；免审时直接生效。"}</Typography.Paragraph>
    </Form>
    {displayed && <Collapse ghost items={[{ key: "parent-reference", label: "主项目原始资料（仅供对照）", children: <SubprojectInheritance snapshot={displayed.snapshot} pmo={pmoEntry} /> }]} />}
    <Modal title="更换主项目？" open={pendingParent !== undefined} okText="确认更换" cancelText="保留当前主项目" onCancel={() => setPendingParent(undefined)} onOk={() => { changeParent(pendingParent ?? undefined); setPendingParent(undefined); }}><Typography.Paragraph>基础信息和分工将重新预填，名称与报价保留；客户变更后须重新确认报价。</Typography.Paragraph></Modal>
    {current && <section className="subproject-records"><Typography.Title level={4}>审批和撤回记录</Typography.Title><Table size="small" rowKey={row => `${String(row.time)}-${row.action}`} scroll={{ x: 620 }} dataSource={records} pagination={false} columns={[{ title: "时间", dataIndex: "time", render: value => formatDateTime(typeof value === "string" ? value : null) }, { title: "操作", dataIndex: "action" }, { title: "操作人", dataIndex: "actor", render: value => String(value || "—") }, { title: "原因", dataIndex: "reason", render: value => String(value || "—") }]} /></section>}
    <Modal title="撤回子项目立项申请" open={withdrawOpen} onCancel={() => setWithdrawOpen(false)} closable={!mutation.pending} mask={{ closable: !mutation.pending }} cancelButtonProps={{ disabled: mutation.pending }} okText="确认撤回" cancelText="取消" okButtonProps={{ danger: true, disabled: !reason.trim() || !current?.can_withdraw, loading: mutation.pending }} onOk={() => {
      if (!current?.can_withdraw || !reason.trim()) return;
      const payload = { version: current.version, reason: reason.trim() };
      void mutation.run(() => api.withdrawSubproject(current.id, { ...payload, idempotency_key: keyFor("withdraw", { id: current.id, ...payload }) }), saved => { setWithdrawOpen(false); changed(saved); });
    }}><Typography.Paragraph>撤回将取消待办并保留历史；原发起人可编辑后重新提交。</Typography.Paragraph><Form.Item label="撤回原因" required><Input.TextArea showCount aria-label="撤回原因" value={reason} onChange={event => setReason(event.target.value)} maxLength={1000} /></Form.Item></Modal>
  </ObjectDetailPage>;
}
