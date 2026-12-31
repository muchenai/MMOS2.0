import { ApprovalHistory } from "../todos/ApprovalProgress";
import { useCallback, useRef, useState } from "react";
import { Alert, Button, Checkbox, Collapse, Descriptions, Form, Input, Modal, Popconfirm, Radio, Select, Space, Table, Typography } from "antd";
import { DateInput, ObjectDetailPage } from "@mmos/ui";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { refreshTodos } from "../todos/api";
import { api, type OptionKind, type Query, type Schema } from "./api";
import { ApplicationBusinessFields } from "./ApplicationBusinessFields";
import { applicationBusinessValues, roleDisplay } from "./applicationFieldDefinitions";
import { companyLabel, contactNames, customerTypeLabel } from "./customerContactDefinitions";
import { FieldDetails, FieldInputs } from "./Fields";
import { display, pricingMethods, requirementGroups } from "./fieldDefinitions";
import { PmoPmSelect } from "./PmoPmSelect";
import { RemoteSelect } from "./RemoteSelect";
import { recognizeRequirement } from "./recognizeRequirement";
import { RequirementAttachments, RequirementFiles } from "./RequirementAttachments";
import { checkRequirementUploads } from "./requirementUploadRules";
import { useMutation, useResource } from "./useResource";
import "./application-detail.css";

type Application = Schema["InitiationApplicationOut"];
type InputData = Schema["UnifiedApplicationInput"];
type Requirement = Schema["InlineRequirement"];
type Source = "inline" | "reference" | "claim" | "none";
type FormValues = Partial<InputData> & { source: Source; unit_price?: string };
type ApplicationData = Pick<Application, "id" | "snapshot" | "requirement_input" | "requirement_id" | "requirement_supplement" | "has_application_files">;
const requirementFields = requirementGroups.flatMap(group => group.fields);
const pricing = pricingMethods.map(value => ({ value, label: value }));
const blankSource: Requirement = {
  name: "", business_type: "", source_text: "", pricing_method: "", confidentiality_level: "",
  business_tags: "", daily_hours: "", domain_knowledge: "", expected_city: "", languages: "",
  personnel_level: "", personnel_profile: "", rule_document_url: "", target_accuracy: "",
  target_efficiency: "", tool_capabilities: "",
};

async function parents(_kind: OptionKind, query: Query, signal: AbortSignal) {
  const page = await api.subprojectParents(query, signal);
  return { count: page.count, items: page.items.map(row => ({ id: row.id, label: row.project_code + " · " + row.project_name })) };
}
async function sources(_kind: OptionKind, query: Query, signal: AbortSignal) {
  const page = await api.requirements({ ...query, status: "CLAIMED" }, signal);
  return { count: page.count, items: page.items.map(row => ({ id: row.id, label: row.requirement_code + " · " + row.name })) };
}

export function ApplicationSource({ application }: { application: ApplicationData }) {
  const source = application.requirement_input;
  const sourceCustomerCode =
    (typeof source?.customer_code === "string" && source.customer_code.trim())
    || (
      source?.customer_id != null
      && application.snapshot?.customer_id === source.customer_id
      && typeof application.snapshot?.customer_code === "string"
      && application.snapshot.customer_code.trim()
    )
    || null;
  const sourceValues = source ? { ...source, customer_code: sourceCustomerCode } : null;
  return <>
    {sourceValues && <FieldDetails values={sourceValues} fields={[
      { name: "requirement_code", label: "需求编号" }, { name: "customer_code", label: "需求客户编号" },
      { name: "source_text", label: "需求原文" }, ...requirementFields,
    ]} />}
    {application.requirement_supplement && <Typography.Paragraph>本轮补充 {application.requirement_supplement}</Typography.Paragraph>}
    {application.has_application_files && <RequirementFiles applicationId={application.id} />}
  </>;
}

export function ProjectPlanFields({ required = false }: { required?: boolean }) {
  return <>
    <Form.Item name="pricing_method" label="计价方式" rules={[{ required, message: "请选择计价方式" }]}>
      <Select allowClear options={pricing} placeholder="请选择计价方式" />
    </Form.Item>
    <Form.Item name="plan_end_date" label="计划结束日期" rules={[{ required, message: "请选择计划结束日期" }]}>
      <DateInput placeholder="请选择计划结束日期" />
    </Form.Item>
    <Form.Item name="rule_document_url" label="规则文档"><Input maxLength={2000} placeholder="请输入 http(s) 规则文档链接，如飞书文档地址" /></Form.Item>
    <Form.Item name="purpose" label="立项背景"><Input.TextArea autoSize={{ minRows: 2, maxRows: 5 }} maxLength={1000} placeholder="简述项目立项背景、客户业务诉求与交付目标" /></Form.Item>
    <Form.Item name="execution_plan" label="执行方案"><Input.TextArea autoSize={{ minRows: 2, maxRows: 6 }} maxLength={20000} placeholder="说明人员分工、排期节奏、质检标准与风险预案" /></Form.Item>
    <Form.Item name="application_note" label="申请说明"><Input.TextArea autoSize={{ minRows: 2, maxRows: 5 }} maxLength={4000} placeholder="补充说明特殊约定、加急原因或其他备注" /></Form.Item>
  </>;
}

export function ProjectTypeFields({ fixed, allowChildren, parentName }: { fixed: boolean; allowChildren: boolean; parentName?: string }) {
  return <>
    <Form.Item name="project_type" label="项目类型">
      <Radio.Group disabled={fixed || !allowChildren} options={[{ value: "ORDINARY", label: "主项目" }, { value: "SUBPROJECT", label: "子项目" }]} />
    </Form.Item>
    <Form.Item noStyle shouldUpdate={(before: FormValues, after: FormValues) => before.project_type !== after.project_type}>
      {({ getFieldValue }) => getFieldValue("project_type") === "SUBPROJECT" && <Form.Item name="parent_id" label="所属主项目" required>
        <RemoteSelect kind="parents" paginated disabled={fixed} loadOptions={parents} initialLabel={parentName} />
      </Form.Item>}
    </Form.Item>
  </>;
}

export function SourcePicker({ label }: { label?: string }) {
  return <Form.Item name="source_requirement_id" label="历史需求" required>
    <RemoteSelect kind="requirements" paginated loadOptions={sources} initialLabel={label} />
  </Form.Item>;
}

function ApplicationEvidence({ row }: { row: Application }) {
  return <>
    {row.submission_history?.length ? <Collapse items={row.submission_history.map((record, i) => {
      const review = row.review_history.find(entry => entry.round === record.round);
      const changes = review?.business_changes;
      const fields = changes && typeof changes === "object" ? Object.entries(changes) : [];
      if (record.quotation_change && typeof record.quotation_change === "object")
        fields.push(["quotation", record.quotation_change]);
      return {
        key: i, label: "第 " + String(record.round) + " 轮 · " + String(record.submitted_at ?? "").slice(0, 10),
        children: <>
          <FieldDetails fields={[{ name: "project_name", label: "项目名称" }, {name:"pm_name", label:"责任 PM"},
            {name:"task_type",label:"任务类型"},{name:"start_date",label:"起始日期"}]}
            values={record.snapshot && typeof record.snapshot === "object" ? record.snapshot : {}} />
          <Descriptions size="small" items={[
            { key: "source", label: "来源需求", children: display(record.requirement_code) },
            { key: "version", label: "来源版本", children: display(record.source_version) },
            { key: "supplement", label: "本轮补充", children: display(record.requirement_supplement) },
          ]} />
          {record.has_files === true && typeof record.round === "number" &&
            <RequirementFiles applicationId={row.id} submissionRound={record.round} />}
          {review && <Descriptions size="small" items={[
            { key: "decision", label: "办理结果", children: review.decision === "RETURNED" ? "已退回" : "已通过" },
            { key: "handler", label: "办理人", children: display(review.reviewer_name) },
            { key: "reason", label: "处理原因", children: display(review.reason) },
            { key: "edit", label: "修改说明", children: display(review.edit_reason) },
          ]} />}
          {fields.length > 0 && <Table size="small" pagination={false} dataSource={fields.map(([key, change]) => ({ key, ...change }))}
            columns={[{title:"字段",dataIndex:"key",render:field => fieldLabels[field] ?? field},
              {title:"提交稿",dataIndex:"before",render:changeDisplay},{title:"审核稿",dataIndex:"after",render:changeDisplay},
              {title:"已生效",dataIndex:"effective",render:display}]} />}
        </>,
      };
    })} /> : null}
  </>;
}

const fieldLabels: Record<string,string> = {
  append_attachment_file_ids:"审核补充件",
  project_name:"项目名称",project_type:"项目类型",customer_id:"客户",task_type:"任务类型",pm_id:"责任 PM",parent_id:"所属主项目",
  start_date:"起始日期",plan_end_date:"计划结束日期",pricing_method:"计价方式",security_level:"密级",execution_plan:"执行方案",purpose:"立项背景",
  customer_type:"客户类型",company_id:"客户主体",customer_poc_ids:"客户 POC",customer_pm_ids:"客户 PM",resource_bp_ids:"资源 BP",
  pa_ids:"PA",qa_lead_ids:"QA 负责人",deputy_pm_id:"代理 PM",mentor_pm_id:"带教 PM",project_tag:"项目标签",terminal:"终端",
  rule_document_url:"规则文档",application_note:"申请说明",source_requirement_id:"来源需求",source_requirement_version:"来源版本",quotation:"报价",
};
function changeDisplay(value: unknown) {
  if (value && typeof value === "object" && "unit_price" in value)
    return String(value.unit_price) + " 元";
  if (value === "ORDINARY" || value === "SUBPROJECT") return value === "ORDINARY" ? "主项目" : "子项目";
  return Array.isArray(value) ? value.join("、") || "—" : display(value);
}

export function ApplicationChanges({ changes, before, restore }: { changes: Record<string, unknown>; before: Record<string, unknown>; restore: (key: string) => void }) {
  return <Table size="small" pagination={false} dataSource={Object.entries(changes).map(([key, after]) => ({ key, before:before[key], after }))}
    columns={[{title:"字段",dataIndex:"key",render:field => fieldLabels[field] ?? field},
      {title:"PM 提交值",dataIndex:"before",render:changeDisplay},{title:"本轮审核值",dataIndex:"after",render:changeDisplay},
      {title:"操作",render:(_,row) => <Button type="link" onClick={() => restore(row.key)}>恢复</Button>}]} />;
}

export function UnifiedApplication({ application: row, navigate, pmo = false, child = false, parentId, allowChildren = false, canSubmitNew = false, reload, deny }: {
  application?: Application; navigate: (path: string) => void; pmo?: boolean; child?: boolean; parentId?: number;
  allowChildren?: boolean; canSubmitNew?: boolean; reload?: () => void; deny?: (error: Error) => void;
}) {
  const [form] = Form.useForm<FormValues>();
  const [confirmDirect, setConfirmDirect] = useState(false);
  const [withdraw, setWithdraw] = useState(false);
  const [reason, setReason] = useState("");
  const [reviewedVersion, setReviewedVersion] = useState<number>();
  const [customPreset, setCustomPreset] = useState(false);
  const [inheritedPm, setInheritedPm] = useState<{ id: number; label: string }>();
  const mutation = useMutation(deny);
  const attempt = useRef<{ content: string; key: string } | null>(null);
  const snapshot = row?.snapshot ?? {};
  const editable = !row || row.can_edit;
  const canSubmit = row ? (pmo ? row.can_direct_initiate : row.can_submit) : canSubmitNew;
  const fixed = parentId ?? row?.entry_parent_id ?? undefined;
  // The detail response also puts a historical reference in requirement_id.
  const boundRequirementId = row?.source_requirement_id ? null : row?.requirement_id;
  const isClaim = row?.initiation_source === "REQUIREMENT_CLAIM" || (!row?.initiation_source && !!boundRequirementId);
  const initialSource: Source = isClaim ? "claim" : row?.source_requirement_id ? "reference" : pmo && !row?.requirement_input ? "none" : "inline";
  const source: Source = Form.useWatch("source", form) ?? initialSource;
  const type = Form.useWatch("project_type", form) ?? (child ? "SUBPROJECT" : "ORDINARY");
  const requiresTrial = Form.useWatch("requires_trial", form);
  const timing = Form.useWatch("quotation_timing", form);
  const parent = Form.useWatch("parent_id", form);
  const selectedPmId = Form.useWatch("pm_id", form);
  const referenceId = Form.useWatch("source_requirement_id", form);
  const linkedId = source === "reference" ? referenceId : source === "claim" && row?.status !== "WITHDRAWN" ? row?.requirement_id : null;
  // A denied optional reference must be replaceable without reloading the whole form.
  const sourceState = useResource(useCallback((signal: AbortSignal) => editable && linkedId
    ? api.requirement(linkedId, signal, source !== "reference") : Promise.resolve(undefined), [editable, linkedId, source]));
  const parentState = useResource(useCallback((signal: AbortSignal) => editable && type === "SUBPROJECT" && parent
    ? api.subprojectInheritance(parent, signal) : Promise.resolve(undefined), [editable, type, parent]));
  const loadPeople = useCallback((_kind: OptionKind, query: Query, signal: AbortSignal) => row
    ? api.applicationPeople(row.id, query, signal) : api.newApplicationPeople(query, signal), [row]);
  const reference = sourceState.data;
  const staleSource = reference && row?.source_requirement_version && reference.id === row.requirement_id && reference.version !== (reviewedVersion ?? row.source_requirement_version);
  const preview = parentState.data;
  const refresh = (saved: Application) => {
    refreshTodos();
    if (row && reload) reload();
    else navigate("/applications/" + saved.id);
  };
  const write = (action: InputData["action"]) => {
    const fields = form.getFieldsValue();
    const { source: mode, requirement_input: inline, unit_price, ...values } = fields;
    const quote = pmo && values.requires_trial === false && unit_price?.trim()
      ? { currency: "CNY" as const, unit_price, pricing_method: values.pricing_method || null } : null;
    const body: InputData = {
      ...values, action, application_id: row?.id, version: row?.version ?? 0, initiation_entry: pmo ? "PMO" : "PM",
      project_type: type, project_name: values.project_name ?? "", entry_source: fixed ? "PROJECT_DETAIL" : "CREATE",
      entry_parent_id: fixed, parent_id: type === "SUBPROJECT" ? parent : null,
      parent_version: type === "SUBPROJECT" ? preview?.parent_version : null,
      purpose: values.purpose ?? "", execution_plan: values.execution_plan ?? "", rule_document_url: values.rule_document_url ?? "",
      application_note: values.application_note ?? "", pricing_method: values.pricing_method || "",
      quotation_reason: values.quotation_reason ?? "", trial_reason: values.trial_reason ?? "",
      requirement_supplement: values.requirement_supplement ?? "", customer_type: values.customer_type || null,
      company_id: values.company_id ?? null, security_level: values.security_level ?? "",
      deputy_pm_id: values.deputy_pm_id ?? null, mentor_pm_id: values.mentor_pm_id ?? null,
      ...(mode === "inline" ? {requirement_input:{ ...blankSource, ...inline }} : {}),
      ...(mode === "none" ? { requirement_input: null } : {}),
      ...(mode === "claim" && reviewedVersion ? {source_requirement_version: reviewedVersion} : {}),
      ...(mode === "reference" ? {source_requirement_id:reference?.id, source_requirement_version: reference?.version, requirement_input:null}
        : {source_requirement_id:null}),
      ...(pmo && row?.can_view_quotation !== false ? {quotation: quote} : {}),
      idempotency_key: "",
    };
    const content = JSON.stringify(body);
    if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
    body.idempotency_key = attempt.current.key;
    return api.saveUnifiedApplication(body);
  };
  const submit = (action: InputData["action"]) => {
    if (action === "SAVE") {
      if (pmo) {
        void form.validateFields(["pm_id"])
          .then(() => mutation.run(() => write(action), refresh))
          .catch(() => { form.scrollToField("pm_id", { block: "center" }); });
        return;
      }
      void mutation.run(() => write(action), refresh);
      return;
    }
    void form.validateFields()
      .then(() => {
        if (action === "DIRECT") setConfirmDirect(true);
        else void mutation.run(() => write(action), refresh);
      })
      .catch((error: { errorFields?: { name: (string | number)[] }[] }) => {
        const first = error?.errorFields?.[0];
        if (first) form.scrollToField(first.name, { block: "center" });
      });
  };
  const disableWrite = mutation.pending || !!staleSource || source === "reference" && !reference || type === "SUBPROJECT" && !preview;
  const sourceSnapshot = row?.requirement_input ?? snapshot;
  const peopleInherited = Boolean(row && row.project_type === "SUBPROJECT" && !row.initiation_source);
  const presetValue = customPreset
    ? "CUSTOM"
    : type === "SUBPROJECT"
      ? requiresTrial === false && timing === "BEFORE_START"
        ? "QUICK"
        : requiresTrial === true && timing === "BEFORE_START"
          ? "RETRIAL"
          : "CUSTOM"
      : requiresTrial === true && timing === "BEFORE_START"
        ? "STANDARD"
        : "CUSTOM";
  const readonlyValues: Record<string, unknown> = {
    ...snapshot,
    customer_id: snapshot.customer_name || "—",
    customer_type: customerTypeLabel(snapshot.customer_type),
    company_id: companyLabel(snapshot.company_snapshot),
    customer_poc_ids: contactNames(snapshot.customer_poc),
    customer_pm_ids: contactNames(snapshot.customer_pm),
    resource_bp_ids: contactNames(snapshot.resource_bp),
    pa_ids: roleDisplay(snapshot, "pa"),
    qa_lead_ids: roleDisplay(snapshot, "qa_lead"),
    deputy_pm_id: snapshot.deputy_pm_name || "—",
    mentor_pm_id: snapshot.mentor_pm_name || "—",
  };
  const initial = {
    ...snapshot, ...applicationBusinessValues(snapshot), source: initialSource,
    requirement_input: initialSource === "inline" && row?.requirement_input ? row.requirement_input : blankSource,
    append_attachment_file_ids:row?.pending_attachment_file_ids,
    source_requirement_id: row?.source_requirement_id, requirement_supplement: row?.requirement_supplement ?? "",
    project_type: child ? "SUBPROJECT" : "ORDINARY", parent_id: fixed ?? row?.parent_id,
    ...(pmo ? { pm_id: (typeof snapshot.pm_id === "number" ? snapshot.pm_id : row?.responsible_pm_id) ?? undefined } : {}),
    requires_trial: snapshot.requires_trial ?? !child, quotation_timing: snapshot.quotation_timing ?? "BEFORE_START",
    auto_create_feishu_group: snapshot.auto_create_feishu_group ?? true, unit_price: row?.quotation?.unit_price,
  };
  const pmInitialLabel = inheritedPm && selectedPmId === inheritedPm.id ? inheritedPm.label : String(snapshot.pm_name ?? "");
  return <div className="application-detail-page">
    <ObjectDetailPage title={String(snapshot.project_name || (pmo ? "直接立项" : "立项申请"))}
      status={row && <EnumTag domain="application" value={row.status} />}
      back={{label:"返回立项申请",onClick:() => navigate("/applications")}}
      actions={<Space wrap>
        {row?.can_review && row.todo_id && <Button onClick={() => navigate("/todos/"+row.todo_id)}>前往审核</Button>}
        {row?.project_id && <Button onClick={() => navigate("/projects/" + row.project_id)}>查看项目</Button>}
        {(row?.can_withdraw || row?.can_force_withdraw) && <Button danger onClick={() => { setReason(""); setWithdraw(true); }}>{row.can_withdraw ? "撤回申请" : "强制撤回申请"}</Button>}
        {editable && <>
          <Button disabled={disableWrite} onClick={() => submit("SAVE")}>保存草稿</Button>
          {canSubmit && (pmo ? <Popconfirm title="确认直接立项？" open={confirmDirect} disabled={disableWrite}
            onOpenChange={open => open ? submit("DIRECT") : setConfirmDirect(false)}
            onConfirm={() => void mutation.run(() => write("DIRECT"), refresh)}>
            <Button type="primary" disabled={disableWrite}>确认立项</Button>
          </Popconfirm>
            : <Button type="primary" disabled={disableWrite} onClick={() => submit("SUBMIT")}>提交审核</Button>)}
        </>}
      </Space>}>
      {row && <ApprovalHistory objectType="project_initiation_request" objectId={row.id}/>}
      {row && <Modal open={withdraw} title={row.can_withdraw ? "撤回申请" : "强制撤回申请"} okText="确认撤回" cancelText="取消撤回" onCancel={() => { setWithdraw(false); setReason(""); }} okButtonProps={{ danger: true, disabled: !reason.trim() || mutation.pending }} onOk={() => {
        const force = !row.can_withdraw && row.can_force_withdraw;
        const operation = force ? api.forceWithdrawApplication : api.withdrawApplication;
        void mutation.run(
          () => child && !force
            ? api.withdrawSubproject(row.id, { version: row.version, reason: reason.trim(), idempotency_key: createIdempotencyKey() })
            : operation(row.id, row.version, reason.trim()),
          next => { setWithdraw(false); setReason(""); refresh(next); },
        );
      }}><Typography.Paragraph>{!row.initiation_source && !child ? "撤回将结束申请、取消待办并保留历史。需求恢复可承接，已过截止时间则下架；再次立项需重新承接。" : "撤回将取消待办并保留历史记录。"}</Typography.Paragraph><Input.TextArea aria-label={row.can_withdraw ? "撤回原因" : "强制撤回原因"} value={reason} onChange={e => setReason(e.target.value)} maxLength={1000} rows={3} showCount /></Modal>}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {row?.review?.reason ? <Alert type="info" title={String(row.review.reason)} /> : null}
      {row && <ApplicationEvidence row={row} />}
      {!editable && row ? <>
        <Descriptions bordered column={{ xs:1, sm:2, lg:3 }} items={[
          {key:"type", label:"项目类型",children:child ? "子项目" : "主项目"},
          {key:"pm",label:"责任 PM",children:display(snapshot.pm_name)},
          {key:"parent",label:"所属主项目",children:display(row.parent_name)},
          {key:"trial",label:"是否跳过试标",children:snapshot.requires_trial ? "否" : "是"},
          {key:"quote",label:"是否延迟报价",children:snapshot.quotation_timing === "BEFORE_START" ? "否" : "是"},
          {key:"group",label:"自动建群",children:row.group_decision || display(snapshot.auto_create_feishu_group)},
        ]} />
        <FieldDetails values={readonlyValues} fields={Object.entries(fieldLabels).filter(([name]) => !["project_type","pm_id","parent_id","quotation"].includes(name)).map(([name,label]) => ({name,label}))} />
        {row.quotation && <Typography.Text>随单报价 {changeDisplay(row.quotation)}</Typography.Text>}
        <ApplicationSource application={row} />
      </> : <Form form={form} layout="vertical" initialValues={initial} className="application-detail-form" disabled={mutation.pending}
        onValuesChange={() => setConfirmDirect(false)}>
        <Typography.Title level={4}>原始需求</Typography.Title>
        <Form.Item name="source" hidden={isClaim || !!boundRequirementId}>
          <Radio.Group options={[{value:"inline",label:"同单新填"},{value:"reference",label:"引用历史"},...(pmo ? [{value:"none",label:"无来源"}] : [])]} />
        </Form.Item>
        {source === "inline" ? <>
          <Form.Item name={["requirement_input","source_text"]} label="需求原文"><Input.TextArea readOnly={!!boundRequirementId} rows={3} maxLength={20000} placeholder="粘贴客户原始需求文本，点击下方「识别并填充」可自动解析字段" /></Form.Item>
          {!boundRequirementId && <Button onClick={() => {
            const current = form.getFieldValue("requirement_input") ?? {};
            const { fields } = recognizeRequirement(String(current.source_text ?? ""));
            form.setFieldsValue({requirement_input: Object.fromEntries(Object.entries(fields).filter(([key]) => current[key] == null || current[key] === ""))});
          }}>识别并填充</Button>}
          <div className="application-fields-grid">
            <Form.Item name={["requirement_input","customer_id"]} label="需求客户" rules={[{ required:true,message:"请选择需求客户" }]}><RemoteSelect kind="customers" disabled={!!boundRequirementId} /></Form.Item>
            <FieldInputs prefix="requirement_input" fields={requirementFields.slice(0,4)} rejectBlankText />
          </div>
          <Collapse items={[{key:"more",label:"需求详情",forceRender:true,children:<div className="application-fields-grid">
            <Form.Item name={["requirement_input","requirement_code"]} label="需求编号"><Input maxLength={64} readOnly={!!boundRequirementId} /></Form.Item>
            <FieldInputs prefix="requirement_input" fields={[...requirementFields.slice(4),{name:"claim_deadline",label:"承接期限",kind:"date"}]} />
          </div>}]} />
          {boundRequirementId && row ? row.has_application_files && <RequirementFiles applicationId={row.id} /> : <Form.Item name={["requirement_input","attachment_file_ids"]} label="需求附件" rules={[{ validator: checkRequirementUploads }]}><RequirementAttachments initiation applicationId={row?.id} /></Form.Item>}
        </> : <>
          {source === "reference" && <>
            <SourcePicker label={String(sourceSnapshot.name ?? "")} />
            {sourceState.error && <Alert type="error" title={sourceState.error.message} />}
            {reference && <FieldDetails fields={requirementFields.slice(0,4)} values={reference} />}
          </>}
          {row?.requirement_id && (source === "claim" || reference?.id === row.requirement_id) && <ApplicationSource application={{ ...row, requirement_input:sourceSnapshot }} />}
        </>}
        {!!staleSource && reference && <Alert type="warning" title="原始需求已更新" description={<FieldDetails values={reference} fields={requirementFields} />} action={<Button onClick={() => setReviewedVersion(reference.version)}>确认新版</Button>} />}
        {(source !== "inline" || !!boundRequirementId || !!row?.pending_attachment_file_ids?.length) && <Form.Item name="append_attachment_file_ids" label={source === "none" ? "申请附件" : "补充件"} rules={[{ validator: checkRequirementUploads }]}><RequirementAttachments initiation applicationId={row?.id} /></Form.Item>}
        {source !== "none" && <Form.Item name="requirement_supplement" label="本轮补充"><Input.TextArea autoSize={{ minRows: 2, maxRows: 5 }} maxLength={20000} placeholder="补充本轮立项的额外要求或变更说明" /></Form.Item>}
        <Typography.Title level={4}>立项资料</Typography.Title>
        {parentState.error && <Alert type="error" title={parentState.error.message} />}
        <div className="application-fields-grid">
          <ProjectTypeFields fixed={!!fixed} allowChildren={allowChildren} parentName={String(preview?.snapshot.main_project_name ?? row?.parent_name ?? "")} />
          {preview && <Form.Item label=" " className="application-inline-action"><Button onClick={() => {
            const inherited = preview.snapshot;
            const inheritedPmId =
              typeof preview.default_pm_id === "number"
                ? preview.default_pm_id
                : preview.default_pm_id === undefined && typeof inherited.pm_id === "number"
                  ? inherited.pm_id
                  : undefined;
            form.setFieldsValue({
              customer_id: typeof inherited.customer_id === "number" ? inherited.customer_id : null,
              task_type: String(inherited.task_type ?? ""),
              security_level: String(inherited.security_level ?? ""),
              execution_plan: String(inherited.execution_plan ?? ""),
              ...(pmo && inheritedPmId !== undefined ? { pm_id: inheritedPmId } : {}),
            });
            if (pmo && inheritedPmId !== undefined) {
              form.setFields([{ name: "pm_id", value: inheritedPmId, errors: [] }]);
              const matchesSnapshotPm = inherited.pm_id == null || inherited.pm_id === inheritedPmId;
              const pmName = matchesSnapshotPm && typeof inherited.pm_name === "string" ? inherited.pm_name.trim() : "";
              const pmNo = matchesSnapshotPm && typeof inherited.pm_employee_no === "string" ? inherited.pm_employee_no.trim() : "";
              const label = pmName && pmNo ? `${pmName} · ${pmNo}` : pmName;
              setInheritedPm(label ? { id: inheritedPmId, label } : undefined);
            }
          }}>带入主项目</Button></Form.Item>}
          {pmo && <Form.Item name="pm_id" label="责任 PM" rules={[{required:true,message:"请选择责任 PM"}]}><PmoPmSelect initialLabel={pmInitialLabel} /></Form.Item>}
          <Form.Item name="project_name" label="项目名称" rules={[{required:true,whitespace:true,message:"请填写项目名称"}]}><Input maxLength={200} placeholder="请输入项目名称" /></Form.Item>
          <ApplicationBusinessFields applicationId={row?.id} snapshot={snapshot} peopleInherited={peopleInherited} loadPeople={loadPeople} tagMaxLength={1000} securityLevelRequired={!isClaim} />
          <ProjectPlanFields required={!isClaim} />
        </div>
        <Typography.Title level={4}>流程安排</Typography.Title>
        {!row && <Form.Item label="预设"><Radio.Group value={presetValue} onChange={event => {
          const next = String(event.target.value);
          if (next === "CUSTOM") {
            setCustomPreset(true);
            return;
          }
          setCustomPreset(false);
          form.setFieldsValue({
            requires_trial: next !== "QUICK", quotation_timing:"BEFORE_START",
          });
        }} options={[
          ...(type === "SUBPROJECT" ? [{value:"QUICK",label:"快捷子项目"},{value:"RETRIAL",label:"重新试标"}] : [{value:"STANDARD",label:"标准主项目"}]),
          {value:"CUSTOM",label:"自定义"},
        ]} /></Form.Item>}
        <div className="application-fields-grid application-process-grid">
          <Form.Item name="requires_trial" label="是否跳过试标" required><Radio.Group onChange={() => setCustomPreset(true)} options={[{value:true,label:"否"},{value:false,label:"是"}]} /></Form.Item>
          <Form.Item name="quotation_timing" label="是否延迟报价" required><Radio.Group onChange={() => setCustomPreset(true)} options={[{value:"BEFORE_START",label:"否"},{value:"DEFERRED_BEFORE_ACCEPTANCE",label:"是"}]} /></Form.Item>
          {pmo && <Form.Item name="auto_create_feishu_group" label=" " valuePropName="checked"><Checkbox>自动创建飞书项目群</Checkbox></Form.Item>}
          {requiresTrial === false && <Form.Item name="trial_reason" label="跳过试标说明"><Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} maxLength={2000} placeholder="说明跳过试标的业务原因，如复购或沿用历史试标" /></Form.Item>}
          {timing === "DEFERRED_BEFORE_ACCEPTANCE" && <Form.Item name="quotation_reason" label="延迟报价说明"><Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} maxLength={2000} placeholder="说明延迟报价原因及预计补齐时间" /></Form.Item>}
          {pmo && row?.can_view_quotation !== false && requiresTrial === false && <Form.Item name="unit_price" label="随单报价"><Input inputMode="decimal" suffix="元" placeholder="选填，如 12.50" /></Form.Item>}
        </div>
      </Form>}
    </ObjectDetailPage>
  </div>;
}
