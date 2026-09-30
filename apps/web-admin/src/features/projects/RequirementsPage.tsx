import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Divider,
  Form,
  Input,
  Select,
  Space,
  Table,
} from "antd";
import {
  EntityListPage,
  FilterPanel,
  ObjectDetailPage,
  ValueTag,
} from "@mmos/ui";
import { api, options, type Schema } from "./api";
import { FieldDetails, FieldInputs } from "./Fields";
import { pickFields, pricingMethods, requirementGroups } from "./fieldDefinitions";
import { recognizeRequirement } from "./recognizeRequirement";
import { RemoteSelect } from "./RemoteSelect";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue } from "../../shared/presentation/DataValue";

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
          <p>粘贴客户原始需求，识别结果会填入右侧空白字段，不会覆盖手工填写的内容。</p>
          <Form.Item
            name="source_text"
            label="原始需求文字"
            rules={[{ max: 20000, message: "原文最多 20000 字" }]}
          >
            <Input.TextArea
              autoSize={{ minRows: 10, maxRows: 18 }}
              maxLength={20000}
              placeholder="例如：项目名称：语音标注；客户：某客户；业务类型：标注"
            />
          </Form.Item>
          <Button type="default" onClick={() => void recognize()} loading={recognizing}>
            识别并填充
          </Button>
          {recognitionNotice && (
            <Alert type={recognitionNotice.type} title={recognitionNotice.text} />
          )}
          <p className="requirement-source-note">创建后原文只读保留，结构化字段仍需人工核对。</p>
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
        {requirementGroups.map((group) => (
          <section key={group.title} className="requirement-fields-section">
            <h2>{group.title}</h2>
            <div className="requirement-fields-grid">
              <FieldInputs fields={group.fields} compact />
            </div>
          </section>
        ))}
        {mutation.error && <Alert type="error" title={mutation.error.message} />}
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
    <ObjectDetailPage
      title="创建需求"
      actions={
        canViewList ? <Button onClick={() => navigate("/requirements")}>返回需求列表</Button> : <Button onClick={() => navigate("/")}>返回工作台</Button>
      }
    >
      {created ? <Space orientation="vertical"><Alert type="success" title={`需求已创建：${created.name}（${created.requirement_code ?? `#${created.id}`}）`} /><Button onClick={() => setCreated(undefined)}>继续创建需求</Button></Space> : <RequirementForm onSaved={(row) => canViewCreatedRecord ? navigate(`/requirements/${row.id}`) : setCreated(row)} />}
    </ObjectDetailPage>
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
  const state = useResource(loader);
  const claimKey = useRef(claimIdempotencyKey(id));
  const claim = useMutation(state.deny);
  const [editing, setEditing] = useState(false);
  const submit = useMutation(state.deny);
  const refresh = () => {
    setEditing(false);
    state.reload();
  };
  if (!state.data)
    return <ResourceState error={state.error} reload={refresh} />;
  const row = state.data;
  return (
    <ObjectDetailPage
      title={row.name}
      description={`需求 ID ${row.requirement_code ?? row.id} · 需求版本 ${row.version} · 客户编号 ${row.customer_id}`}
      actions={
        <Space>
          <Button onClick={() => navigate("/requirements")}>
            返回需求列表
          </Button>
          <Button onClick={refresh}>刷新需求</Button>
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
      {row.can_edit && editing ? (
        <RequirementForm
          key={row.version}
          current={row}
          onSaved={refresh}
          onDenied={state.deny}
        />
      ) : (
        <>
          {!readOnly && (
            <section className="requirement-original-detail">
              <Divider titlePlacement="left">原始需求文字</Divider>
              <p>{row.source_text || "创建时未提供原始需求文字"}</p>
            </section>
          )}
          {requirementGroups.map((group) => (
            <section key={group.title}>
              <Divider titlePlacement="left">{group.title}</Divider>
              <FieldDetails fields={group.fields} values={row} />
            </section>
          ))}
        </>
      )}
    </ObjectDetailPage>
  );
}
export function RequirementsList({
  navigate,
  readOnly = false,
  title = "需求列表",
  canCreate = false,
  canClaim = false,
}: {
  navigate: (path: string) => void;
  readOnly?: boolean;
  title?: string;
  canCreate?: boolean;
  canClaim?: boolean;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState<"ALL" | "DRAFT" | "INCOMPLETE" | "AVAILABLE" | "CLAIMED">(readOnly ? "AVAILABLE" : "ALL");
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.requirements(
        { search, offset: (page - 1) * 20, limit: 20, status: status === "ALL" ? undefined : status },
        signal,
      ),
    [search, page, status],
  );
  const state = useResource(loader);
  const claimMutation = useMutation(state.deny);
  return (
    <EntityListPage
      title={title}
      actions={
        canCreate && (
          <Button type="primary" onClick={() => navigate("/requirements/new")}>
            创建需求
          </Button>
        )
      }
    >
      <FilterPanel>
        {!readOnly && <Select
          aria-label="需求状态"
          value={status}
          style={{ minWidth: 160 }}
          onChange={(value) => {
            setStatus(value);
            setPage(1);
          }}
          options={[
            { value: "ALL", label: "全部状态" },
            { value: "DRAFT", label: enumLabel("requirement", "DRAFT") },
            { value: "INCOMPLETE", label: enumLabel("requirement", "INCOMPLETE") },
            { value: "AVAILABLE", label: enumLabel("requirement", "AVAILABLE") },
            { value: "CLAIMED", label: enumLabel("requirement", "CLAIMED") },
          ]}
        />}
        <Input.Search
          aria-label="搜索需求"
          placeholder="搜索需求名称或需求 ID"
          onSearch={(value) => {
            setSearch(value);
            setPage(1);
            state.reload();
          }}
        />
        <Button onClick={state.reload}>刷新列表</Button>
      </FilterPanel>
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 600 }}
          locale={{ emptyText: "暂无需求" }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.count,
            showSizeChanger: false,
            onChange: (value) => {
              setPage(value);
              state.reload();
            },
          }}
          columns={[
            { title: "需求 ID", dataIndex: "requirement_code", render: (value: string | null, row) => <CodeValue value={value ?? row.id} /> },
            {
              title: "需求名称",
              dataIndex: "name",
              render: (value: string, row) => (
                <Button
                  type="link"
                  onClick={() => navigate(`/requirements/${row.id}`)}
                >
                  {value}
                </Button>
              ),
            },
            { title: "客户编号", dataIndex: "customer_id", render: (value: number | null) => <CodeValue value={value} /> },
            { title: "业务类型", dataIndex: "business_type", render: (value: string) => <ValueTag label={value || "—"} detail={value || undefined} /> },
            { title: "密级标记", dataIndex: "confidentiality_level", render: (value: string) => <ValueTag label={value || "—"} detail={value ? "密级仅作标记，不控制访问权限" : undefined} /> },
            {
              title: "状态",
              dataIndex: "status",
              render: (value: string | undefined) => <EnumTag domain="requirement" value={value ?? "DRAFT"} />,
            },
            ...(canClaim
              ? [
                  {
                    title: "操作",
                    key: "actions",
                    render: (_: unknown, row: Schema["RequirementListItem"]) =>
                      row.can_claim ? (
                        <Button
                          loading={claimMutation.pending}
                          onClick={() =>
                            void claimMutation.run(
                              () =>
                                api.claimRequirement(
                                  row.id,
                                  row.version,
                                  `claim-${row.id}-${Date.now()}`,
                                ),
                              (application) => navigate(`/applications/${application.id}`),
                            )
                          }
                        >
                          承接需求
                        </Button>
                      ) : null,
                  },
                ]
              : []),
          ]}
        />
      )}
      {claimMutation.error && (
        <Alert type="error" title={claimMutation.error.message} />
      )}
    </EntityListPage>
  );
}
