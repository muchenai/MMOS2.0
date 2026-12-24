import { OperationTimeline } from "../audit/BusinessAudit";
import { requirementReturnTo } from "./requirementFilters";
import { useReturnOrigin } from "../../shared/navigation/pilotNavigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Form,
  Input,
  Modal,
  Space,
} from "antd";
import {
  ObjectDetailPage,
} from "@mmos/ui";
import { api, ApiError, options, type Schema } from "./api";
import { FieldInputs } from "./Fields";
import { pickFields, pricingMethods, requirementGroups } from "./fieldDefinitions";
import { recognizeRequirement } from "./recognizeRequirement";
import { RemoteSelect } from "./RemoteSelect";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { RequirementAttachments, RequirementFiles } from "./RequirementAttachments";
import { checkRequirementUploads } from "./requirementUploadRules";
import { RequirementOverview } from "./RequirementOverview";
import { DateTimeValue } from "../../shared/presentation/DataValue";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { PmoApplicationPicker } from "./PmoApplicationPicker";

function requirementFieldErrors(error: Error | undefined) {
  if (!(error instanceof ApiError)) return [];
  if (error.status === 409 && error.message === "需求名称已存在，请使用其他名称") {
    return [{ name: "name", errors: [error.message] }];
  }
  const fields = requirementGroups.flatMap(group => group.fields);
  return error.validationFields.flatMap(issue => {
    const field = fields.find(candidate => candidate.name === issue.name);
    if (!field) return [];
    const required = ["missing", "string_too_short"].includes(issue.type);
    return [{ name: field.name, errors: [required ? `请填写${field.label}` : `${field.label}格式或取值不符合要求`] }];
  });
}

function RequirementForm({
  current,
  onSaved,
  onDenied,
}: {
  current?: Schema["RequirementOut"];
  onSaved: (row: Schema["RequirementOut"]) => void;
  onDenied?: (error: Error) => void;
}) {
  const mutation = useMutation(onDenied);
  const [form] = Form.useForm();
  const fieldErrors = requirementFieldErrors(mutation.error);
  useEffect(() => {
    const errors = requirementFieldErrors(mutation.error);
    if (!errors.length) return;
    form.setFields(errors);
    form.scrollToField(errors[0].name, { behavior: "smooth", block: "center" });
  }, [form, mutation.error]);
  const customerId = Form.useWatch("customer_id", form);
  const [recognizedCustomer, setRecognizedCustomer] = useState<{ id: number; label: string }>();
  const [recognizing, setRecognizing] = useState(false);
  const [recognitionWarnings, setRecognitionWarnings] = useState<string[]>([]);
  const [recognitionNotice, setRecognitionNotice] = useState<{
    type: "info" | "warning";
    text: string;
  }>();
  const recognitionAttempt = useRef(0);
  useEffect(
    () => () => {
      recognitionAttempt.current += 1;
    },
    [],
  );

  const recognize = async () => {
    const source = String(form.getFieldValue("source_text") ?? "");
    if (!source.trim()) {
      setRecognitionNotice({ type: "warning", text: "请先粘贴原始需求文字。" });
      return;
    }
    const attempt = ++recognitionAttempt.current;
    const recognized = recognizeRequirement(source);
    setRecognitionWarnings(recognized.warnings ?? []);
    const existing = form.getFieldsValue(true) as Record<string, unknown>;
    const fields = Object.fromEntries(
      Object.entries(recognized.fields).filter(
        ([key]) =>
          existing[key] === undefined ||
          existing[key] === null ||
          existing[key] === "",
      ),
    );
    form.setFieldsValue(fields);
    if (!recognized.customerName || existing.customer_id) {
      setRecognitionNotice({
        type: "info",
        text: `已填充 ${Object.keys(fields).length} 个字段；未识别的字段请人工补充。`,
      });
      return;
    }
    setRecognizing(true);
    try {
      const matches = await options(
        "customers",
        { search: recognized.customerName, offset: 0, limit: 100 },
        new AbortController().signal,
      );
      if (attempt !== recognitionAttempt.current) return;
      const exact = matches.items.filter((row) => {
        const separator = row.label.indexOf(" · ");
        return (
          separator >= 0 &&
          row.label.slice(separator + 3).trim().normalize("NFKC") ===
            recognized.customerName.trim().normalize("NFKC")
        );
      });
      if (
        matches.count <= 100 &&
        exact.length === 1 &&
        !form.getFieldValue("customer_id")
      ) {
        setRecognizedCustomer(exact[0]);
        form.setFieldValue("customer_id", exact[0].id);
      }
      setRecognitionNotice({
        type: exact.length === 1 && matches.count <= 100 ? "info" : "warning",
        text:
          exact.length === 1 && matches.count <= 100
            ? `已填充 ${Object.keys(fields).length + 1} 个字段，请核对后创建。`
            : `已填充 ${Object.keys(fields).length} 个字段；客户未能唯一匹配，请从客户主库手动选择。`,
      });
    } catch {
      if (attempt === recognitionAttempt.current)
        setRecognitionNotice({
          type: "warning",
          text: "已填充文字字段；客户查询失败，请手动选择或稍后重试识别。",
        });
    } finally {
      if (attempt === recognitionAttempt.current) setRecognizing(false);
    }
  };
  return (
    <Form
      form={form}
      layout="vertical"
      scrollToFirstError={{ behavior: "smooth", block: "center" }}
      className={current ? "requirement-editor-form" : "requirement-create-form"}
      initialValues={current}
      onFinish={(values: Record<string, unknown>) => {
        const body = {
          ...pickFields(
            requirementGroups.flatMap((group) => group.fields),
            values,
          ),
          ...(current ? { append_attachment_file_ids: values.append_attachment_file_ids ?? [] } : { attachment_file_ids: values.attachment_file_ids ?? [] }),
          customer_id: current?.customer_id ?? values.customer_id,
          source_text: current?.source_text ?? values.source_text ?? "",
          claim_deadline: current?.claim_deadline ?? values.claim_deadline ?? null,
          ...(!current
            ? { requirement_code: String(values.requirement_code ?? "").trim() || null }
            : {}),
        } as Schema["RequirementCreateInput"];
        void mutation.run(() => api.saveRequirement(body, current), onSaved);
      }}
    >
      {!current && (
        <aside className="requirement-source-panel" aria-label="原文识别">
          <h2>原文识别</h2>

          <Form.Item
            name="source_text"
            label="原始需求文字"
            rules={[{ max: 20000, message: "原文最多 20000 字" }]}
          >
            <Input.TextArea
              autoSize={{ minRows: 8, maxRows: 26 }}
              maxLength={20000}
              placeholder="粘贴需求原文"
            />
          </Form.Item>
          <Button block onClick={() => void recognize()} loading={recognizing}>
            识别并填充
          </Button>
          {recognitionNotice && (
            <Alert type={recognitionNotice.type} title={recognitionNotice.text} />
          )}
          {recognitionWarnings.length > 0 && <Alert
            type="warning"
            title="以下内容需要核对"
            description={<ul style={{ paddingLeft: 18, margin: 0 }}>{recognitionWarnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>}
          />}

        </aside>
      )}
      <div className="requirement-fields-panel">
        {current?.attachment_count ? <RequirementFiles requirementId={current.id} /> : null}
        {(!current || ["DRAFT","INCOMPLETE","AVAILABLE","OFFLINE"].includes(current.status)) &&
          <Form.Item name={current ? "append_attachment_file_ids" : "attachment_file_ids"} label={current ? "补充件" : "原始附件"} rules={[{ validator: checkRequirementUploads }]}>
            <RequirementAttachments />
          </Form.Item>}
        <Alert
          type="info"
          title="客户与需求 ID 创建后不可修改；密级仅为资料标记。"
        />
        {current?.pricing_method && !pricingMethods.some((value) => value === current.pricing_method) && (
          <Alert
            type="warning"
            title={`历史计价方式“${current.pricing_method}”不在当前选项中，请重新选择后保存；原记录不会被自动转换。`}
          />
        )}
        {current?.claim_deadline && !current.expires_at && <Alert type="warning"
          title={`历史认领截止日期：${current.claim_deadline}；补充需求截止时间的小时后才启用自动下架。`} />}
        <section className="requirement-fields-section requirement-identity-section">
        <h2>客户与需求</h2>
        <div className="requirement-fields-grid">
        {current ? (
          <Form.Item label="需求 ID">
            <Input value={current.requirement_code ?? String(current.id)} disabled />
          </Form.Item>
        ) : (
          <Form.Item
            name="requirement_code"
            label="需求 ID"
            extra="可从原文识别；留空由系统生成。创建后不可修改。"
            rules={[
              { max: 64, message: "需求 ID 最多 64 个字符" },
              {
                pattern: /^[A-Za-z0-9][A-Za-z0-9-]*$/,
                message: "仅限字母、数字、连字符，以字母或数字开头",
              },
            ]}
          >
            <Input maxLength={64} placeholder="例如 REQ-2026-001" />
          </Form.Item>
        )}
        {current ? (
          <Form.Item label="客户（不可修改）">
            <Input value={[current.customer_name, current.customer_code].filter(Boolean).join(" · ") || "已关联客户"} disabled />
          </Form.Item>
        ) : (
          <Form.Item
            name="customer_id"
            label="客户"
            rules={[{ required: true, message: "请选择客户" }]}
          >
            <RemoteSelect kind="customers" initialLabel={recognizedCustomer?.id === customerId ? recognizedCustomer?.label : undefined} />
          </Form.Item>
        )}
        {!current && <FieldInputs fields={requirementGroups[0].fields.filter((field) => field.name === "name")} compact rejectBlankText />}
        </div>
        </section>
        {(current ? requirementGroups : [
          { title: "业务信息", fields: requirementGroups[0].fields.filter((field) => field.name !== "name") },
          { title: "人员要求", fields: requirementGroups[1].fields.filter((field) => ["personnel_profile", "headcount", "personnel_level", "accepts_part_time"].includes(field.name)) },
          { title: "资源排期", fields: requirementGroups[1].fields.filter((field) => !["personnel_profile", "headcount", "personnel_level", "accepts_part_time"].includes(field.name)) },
          { ...requirementGroups[2], title: "交付目标与文档" },
        ]).map((group) => (
          <section key={group.title} className="requirement-fields-section">
            <h2>{group.title}</h2>
            <div className="requirement-fields-grid">
              <FieldInputs fields={group.fields} compact rejectBlankText />
            </div>
          </section>
        ))}
        {mutation.error && (!(mutation.error instanceof ApiError) || !fieldErrors.length || (mutation.error.status !== 409 && fieldErrors.length !== mutation.error.validationFields.length)) && <Alert type="error" title={mutation.error.message} />}
        <div className="requirement-form-actions">
        {!current && <span>核对客户与需求 ID，创建后不可修改。</span>}
        <Button
          type="primary"
          htmlType="submit"
          loading={mutation.pending}
          disabled={
            !!current &&
            !!mutation.error &&
            "status" in mutation.error &&
            mutation.error.status === 409 && !fieldErrors.length
          }
        >
          {current ? "保存需求" : "创建需求"}
        </Button>
        </div>
      </div>
    </Form>
  );
}

function claimIdempotencyKey(id: number) {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  const suffix = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `claim-${id}-${suffix}`;
}
export function RequirementDetail({
  id,
  navigate,
  readOnly = false,
  canClaim,
  canPmoInitiate = false,
}: {
  id: number;
  navigate: (path: string) => void;
  readOnly?: boolean;
  canClaim: boolean;
  canPmoInitiate?: boolean;
}) {
  const origin = useReturnOrigin(`requirement:${id}`);
  const hasExplicitReturnTo =
    typeof window !== "undefined" && new URLSearchParams(window.location.search).has("return_to");
  const backTarget = hasExplicitReturnTo
    ? { label: "返回需求列表", path: requirementReturnTo() }
    : origin?.pathname === "/applications"
      ? { label: "返回立项申请", path: "/applications" }
      : origin && /^\/projects\/[1-9]\d*(?:\/.*)?$/.test(origin.pathname)
        ? { label: "返回项目详情", path: origin.path }
        : { label: "返回需求列表", path: "/requirements" };
  const loader = useCallback(
    (signal: AbortSignal) => api.requirement(id, signal),
    [id],
  );
  const state = useResource(loader, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const claimKey = useRef(claimIdempotencyKey(id));
  const claim = useMutation(state.deny);
  const [editing, setEditing] = useState(false);
  const [pmoRequirement, setPmoRequirement] = useState<Schema["PmoRequirementPage"]["items"][number]>();
  const unpublish = useMutation(state.deny);
  const relist = useMutation(state.deny);
  const [unpublishOpen, setUnpublishOpen] = useState(false);
  const [unpublishForm] = Form.useForm<{ reason: string }>();
  const refresh = () => {
    setEditing(false);
    state.reload();
  };
  if (!state.data)
    return <ResourceState error={state.error} reload={refresh} />;
  const row = state.data;
  const currentClaim = ["CLAIMING", "CLAIMED"].includes(row.status) ? row.claim : null;
  return (
    <div className="requirement-detail-page">
    <ObjectDetailPage
      title={row.name}
      back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }}
      status={<EnumTag domain="requirement" value={row.status === "ACTIVE" ? "DRAFT" : row.status} />}
      description={`需求 ID ${row.requirement_code ?? row.id}`}
      actions={
        <Space wrap>
          {currentClaim && <Button type="primary" onClick={() => navigate(`/applications/${currentClaim.application_id}`)}>查看承接详情</Button>}
          {row.can_edit && (
            <Button onClick={() => setEditing(!editing)}>
              {editing ? "取消编辑" : "编辑需求"}
            </Button>
          )}
          {row.can_relist && <Button loading={relist.pending} onClick={() => void relist.run(async () => {
              try { return await api.relistRequirement(row.id, row.version); }
              catch (error) { if (error instanceof ApiError && error.status === 409) refresh(); throw error; }
            }, refresh)}>重新上架</Button>}
          {row.can_unpublish && <Button danger disabled={unpublish.pending}
            onClick={() => { unpublishForm.resetFields(); setUnpublishOpen(true); }}>下架需求</Button>}
          {canPmoInitiate && row.status === "AVAILABLE" && <Button type="primary" onClick={() => setPmoRequirement({ id: row.id, version: row.version, label: row.name })}>发起立项申请</Button>}
          {!canPmoInitiate && row.can_claim && canClaim && (
            <Button
              type="primary"
              loading={claim.pending}
              onClick={() =>
                void claim.run(
                  () => api.claimRequirement(row.id, row.version, claimKey.current),
                  (application) => navigate(`/applications/${application.id}`),
                )
              }
            >
              发起立项申请
            </Button>
          )}
        </Space>
      }
    >
      {row.status === "AVAILABLE" && !canClaim && !canPmoInitiate && (
        <Alert type="info" title="无法发起立项，请核对权限和人员关联。" />
      )}
      <OperationTimeline objectType="requirement" objectId={row.id}/>
      {claim.error && <Alert type="error" title={claim.error.message} />}
      {canPmoInitiate && pmoRequirement && <PmoApplicationPicker requirement={pmoRequirement} navigate={navigate} onClose={() => { setPmoRequirement(undefined); state.reload(); }} />}
      {relist.error && <Alert type="error" title={relist.error.message} />}
      {row.status === "OFFLINE" && <Alert type="warning" title="需求已下架，无法再承接"
        description={<>{row.unpublish_source === "DEADLINE" ? "截止自动下架" : "手动下架"}{row.unpublish_reason?.trim() ? `：${row.unpublish_reason.trim()}` : ""}
          {row.unpublished_at && <> · 下架时间：<DateTimeValue value={row.unpublished_at} /></>}</>} />}
      <Modal title="下架需求" open={unpublishOpen && !!row.can_unpublish} destroyOnHidden
        okText="确认下架" cancelText="取消" confirmLoading={unpublish.pending}
        okButtonProps={{ danger: true }} cancelButtonProps={{ disabled: unpublish.pending }}
        closable={!unpublish.pending} keyboard={!unpublish.pending} mask={{ closable: !unpublish.pending }}
        onCancel={() => setUnpublishOpen(false)} onOk={() => unpublishForm.submit()}>
        <Alert type="warning" title="下架后不可承接，记录保留；仅限未承接需求。" />
        <Form form={unpublishForm} layout="vertical" onFinish={({ reason }) => {
          void unpublish.run(() => api.unpublishRequirement(row.id, row.version, (reason ?? "").trim()), () => {
            setUnpublishOpen(false); refresh();
          });
        }}>
          <Form.Item name="reason" label="下架原因" rules={[
            { required: (row.flow_revision ?? 1) < 7, whitespace: (row.flow_revision ?? 1) < 7, message: "请填写下架原因" },
            { max: 1000, message: "下架原因最多 1000 字" },
          ]}><Input.TextArea rows={3} maxLength={1000} showCount disabled={unpublish.pending} /></Form.Item>
        </Form>
        {unpublish.error && <Alert type="error" title={unpublish.error.message} />}
      </Modal>
      {row.can_edit && editing ? (
        <RequirementForm
          key={row.version}
          current={row}
          onSaved={refresh}
          onDenied={state.deny}
        />
      ) : (
        <>
          <RequirementOverview row={row} readOnly={readOnly} />
          {row.attachment_count ? <RequirementFiles requirementId={row.id} /> : null}
        </>
      )}
    </ObjectDetailPage>
    </div>
  );
}
export { RequirementsList } from "./RequirementsList";
