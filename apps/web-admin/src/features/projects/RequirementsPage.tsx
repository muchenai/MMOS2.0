import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Collapse,
  Form,
  Input,
  Modal,
  Space,
} from "antd";
import {
  ObjectDetailPage,
} from "@mmos/ui";
import { api, options, type Schema } from "./api";
import { FieldInputs } from "./Fields";
import { display, safeLink, pickFields, pricingMethods, requirementGroups } from "./fieldDefinitions";
import { recognizeRequirement } from "./recognizeRequirement";
import { RemoteSelect } from "./RemoteSelect";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { DateTimeValue } from "../../shared/presentation/DataValue";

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
          customer_id: current?.customer_id ?? values.customer_id,
          source_text: current?.source_text ?? values.source_text ?? "",
          claim_deadline: current?.claim_deadline ?? values.claim_deadline ?? null,
          ...(!current
            ? { requirement_code: String(values.requirement_code ?? "").trim() || null }
            : {}),
        } as Schema["RequirementInput"];
        void mutation.run(() => api.saveRequirement(body, current), onSaved);
      }}
    >
      {!current && (
        <aside className="requirement-source-panel" aria-label="原文识别">
          <h2>原文识别</h2>
          <p>已有客户需求文字？粘贴后识别，自动补充表单中的空白字段。</p>
          <Form.Item
            name="source_text"
            label="原始需求文字"
            rules={[{ max: 20000, message: "原文最多 20000 字" }]}
          >
            <Input.TextArea
              autoSize={{ minRows: 20, maxRows: 26 }}
              maxLength={20000}
              placeholder="例如：项目名称：语音标注；客户：某客户；业务类型：标注"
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
          <p className="requirement-source-note">也可直接填写表单。识别不会覆盖已填内容，请核对后创建；原文创建后只读保留。</p>
        </aside>
      )}
      <div className="requirement-fields-panel">
        <Alert
          type="info"
          title="客户与需求 ID 在创建后不可修改。密级仅作为资料标记；效率、准确率与工时按业务描述填写。"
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
                message: "需求 ID 只能包含字母、数字和连字符，且须以字母或数字开头",
              },
            ]}
          >
            <Input maxLength={64} placeholder="例如 REQ-2026-001" />
          </Form.Item>
        )}
        {current ? (
          <p>客户编号：{current.customer_id}（不可修改）</p>
        ) : (
          <Form.Item
            name="customer_id"
            label="客户"
            rules={[{ required: true, message: "请选择客户" }]}
          >
            <RemoteSelect kind="customers" />
          </Form.Item>
        )}
        {!current && <FieldInputs fields={requirementGroups[0].fields.filter((field) => field.name === "name")} compact />}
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
              <FieldInputs fields={group.fields} compact />
            </div>
          </section>
        ))}
        {mutation.error && <Alert type="error" title={mutation.error.message} />}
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
            mutation.error.status === 409
          }
        >
          {current ? "保存需求" : "创建需求"}
        </Button>
        </div>
      </div>
    </Form>
  );
}
export function RequirementCreate({
  navigate,
  canViewList,
  canViewCreatedRecord,
}: {
  navigate: (path: string) => void;
  canViewList: boolean;
  canViewCreatedRecord: boolean;
}) {
  const [created, setCreated] = useState<Schema["RequirementOut"]>();
  return (
    <div className="requirement-create-page">
    <ObjectDetailPage
      title="创建需求"
      description="录入客户需求，明确人员安排与交付目标。带 * 的字段为必填项。"
      actions={
        canViewList ? <Button onClick={() => navigate("/requirements")}>返回需求列表</Button> : <Button onClick={() => navigate("/")}>返回工作台</Button>
      }
    >
      {created ? <Space orientation="vertical"><Alert type="success" title={`需求已创建：${created.name}（${created.requirement_code ?? `#${created.id}`}）`} /><Button onClick={() => setCreated(undefined)}>继续创建需求</Button></Space> : <RequirementForm onSaved={(row) => canViewCreatedRecord ? navigate(`/requirements/${row.id}`) : setCreated(row)} />}
    </ObjectDetailPage>
    </div>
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
}: {
  id: number;
  navigate: (path: string) => void;
  readOnly?: boolean;
  canClaim: boolean;
}) {
  const loader = useCallback(
    (signal: AbortSignal) => api.requirement(id, signal),
    [id],
  );
  const state = useResource(loader, { refreshOnPermissionsChanged: true });
  const claimKey = useRef(claimIdempotencyKey(id));
  const claim = useMutation(state.deny);
  const [editing, setEditing] = useState(false);
  const submit = useMutation(state.deny);
  const unpublish = useMutation(state.deny);
  const [unpublishOpen, setUnpublishOpen] = useState(false);
  const [unpublishForm] = Form.useForm<{ reason: string }>();
  const refresh = () => {
    setEditing(false);
    state.reload();
  };
  if (!state.data)
    return <ResourceState error={state.error} reload={refresh} />;
  const row = state.data;
  const currentClaim = row.status === "CLAIMED" ? row.claim : null;
  const detailSection = (title: string, names: string[]) => (
    <section className="requirement-detail-section" aria-label={title}>
      <h2>{title}</h2>
      <dl className="requirement-detail-fields">
        {requirementGroups.flatMap((group) => group.fields).filter((field) => names.includes(field.name)).map((field) => {
          const value = row[field.name as keyof typeof row];
          return <div key={field.name} className={field.kind === "long" ? "requirement-detail-field--wide" : undefined}>
            <dt>{field.label}</dt>
            <dd>{field.kind === "url" && typeof value === "string" && safeLink(value)
              ? <a href={value} target="_blank" rel="noopener noreferrer">打开规则文档 ↗</a>
              : display(value)}</dd>
          </div>;
        })}
      </dl>
    </section>
  );
  return (
    <div className="requirement-detail-page">
    <ObjectDetailPage
      title={row.name}
      description={`需求 ID ${row.requirement_code ?? row.id} · 需求版本 ${row.version} · 客户编号 ${row.customer_id}`}
      actions={
        <Space wrap>
          <Button onClick={() => navigate("/requirements")}>
            返回需求列表
          </Button>
          <Button onClick={refresh}>刷新需求</Button>
          {currentClaim && <Button type="primary" onClick={() => navigate(`/applications/${currentClaim.application_id}`)}>查看承接详情</Button>}
          {row.can_submit && (
            <Button
              loading={submit.pending}
              onClick={() => void submit.run(() => api.submitRequirement(row.id, row.version), refresh)}
            >
              提交校验
            </Button>
          )}
          {row.can_edit && (
            <Button onClick={() => setEditing(!editing)}>
              {editing ? "取消编辑" : "编辑需求"}
            </Button>
          )}
          {row.can_unpublish && <Button danger disabled={unpublish.pending}
            onClick={() => { unpublishForm.resetFields(); setUnpublishOpen(true); }}>下架需求</Button>}
          {row.can_claim && canClaim && (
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
      {row.status === "AVAILABLE" && !canClaim && (
        <Alert type="info" title="当前账号不满足发起立项申请的条件，请联系管理员核对权限和人员关联。" />
      )}
      {claim.error && <Alert type="error" title={claim.error.message} />}
      {submit.error && <Alert type="error" title={submit.error.message} />}
      {row.status === "OFFLINE" && <Alert type="warning" title="需求已下架，无法再承接"
        description={<>{row.unpublish_source === "DEADLINE" ? "截止自动下架" : "手动下架"}：{row.unpublish_reason}
          {row.unpublished_at && <> · 下架时间：<DateTimeValue value={row.unpublished_at} /></>}</>} />}
      <Modal title="下架需求" open={unpublishOpen && !!row.can_unpublish} destroyOnHidden
        okText="确认下架" cancelText="取消" confirmLoading={unpublish.pending}
        okButtonProps={{ danger: true }} cancelButtonProps={{ disabled: unpublish.pending }}
        closable={!unpublish.pending} keyboard={!unpublish.pending} mask={{ closable: !unpublish.pending }}
        onCancel={() => setUnpublishOpen(false)} onOk={() => unpublishForm.submit()}>
        <Alert type="warning" title="下架后无法再承接，需求记录将保留。此操作仅针对未承接需求。" />
        <Form form={unpublishForm} layout="vertical" onFinish={({ reason }) => {
          void unpublish.run(() => api.unpublishRequirement(row.id, row.version, reason.trim()), () => {
            setUnpublishOpen(false); refresh();
          });
        }}>
          <Form.Item name="reason" label="下架原因" rules={[
            { required: true, whitespace: true, message: "请填写下架原因" },
            { max: 1000, message: "下架原因最多 1000 字" },
          ]}><Input.TextArea rows={3} maxLength={1000} disabled={unpublish.pending} /></Form.Item>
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
          <section className="requirement-detail-summary" aria-label="需求概况">
            <div><span>当前状态</span><EnumTag domain="requirement" value={row.status === "ACTIVE" ? "DRAFT" : row.status} /></div>
            <div><span>业务类型</span><strong>{display(row.business_type)}</strong></div>
            <div><span>需求人数</span><strong>{row.headcount == null ? "—" : `${row.headcount} 人`}</strong></div>
            <div><span>计价方式</span><strong>{display(row.pricing_method)}</strong></div>
            <div><span>需求截止时间</span><DateTimeValue value={row.expires_at} />
              {!row.expires_at && row.claim_deadline && <small>历史日期 {row.claim_deadline}（未启用自动下架）</small>}</div>
          </section>
          {currentClaim && <section className="requirement-detail-summary" aria-label="承接信息">
            <div><span>承接人</span><strong>{currentClaim.claimant_name}</strong></div>
            <div><span>承接时间</span><DateTimeValue value={currentClaim.claimed_at} /></div>
            <div><span>申请状态</span><EnumTag domain="application" value={currentClaim.application_status} /></div>
          </section>}
          <div className="requirement-detail-columns">
            <div>
              {detailSection("需求说明", ["confidentiality_level", "business_tags", "domain_knowledge", "languages", "tool_capabilities"])}
              {detailSection("交付目标与文档", ["rule_document_url", "target_efficiency", "target_accuracy"])}
            </div>
            <div>
              {detailSection("人员要求", ["personnel_profile", "personnel_level", "accepts_part_time"])}
              {detailSection("资源排期", ["expected_city", "resource_start_date", "resource_end_date", "daily_hours"])}
            </div>
          </div>
          {!readOnly && <Collapse className="requirement-detail-source" items={[{
            key: "source", label: "原始需求文字",
            children: <p>{row.source_text || "创建时未提供原始需求文字"}</p>,
          }]} />}
        </>
      )}
    </ObjectDetailPage>
    </div>
  );
}
export { RequirementsList } from "./RequirementsList";
