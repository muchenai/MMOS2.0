import { useCallback, useState } from "react";
import {
  Alert,
  App,
  Button,
  Card,
  Divider,
  Drawer,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
} from "antd";
import {
  BulbOutlined,
  CheckCircleOutlined,
  DownloadOutlined,
  FileAddOutlined,
  FileDoneOutlined,
  FilterOutlined,
  HistoryOutlined,
  PlusOutlined,
  SearchOutlined,
  SendOutlined,
} from "@ant-design/icons";
import { ObjectDetailPage } from "@enterprise-erp/ui";
import { api, options, type Schema } from "./api";
import { FieldDetails, FieldInputs } from "./Fields";
import {
  pickFields,
  projectStatusLabel,
  requirementGroups,
  safeLink,
} from "./fieldDefinitions";
import {
  dateOrNull,
  FIELD_GROUPS,
  rangeOrNull,
  recognizeRequirement,
  REQUIRED_FIELDS,
} from "./requirementIntake";
import { RemoteSelect } from "./RemoteSelect";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";

const PAGE_SIZE = 8;

type RequirementView = Schema["RequirementOut"] & {
  customer_name?: string;
  created_at?: string;
  source_text?: string;
};

type RequirementDraft = {
  key: string;
  id?: number;
  version?: number;
  statusLabel: string;
  createdAt: string;
  summary: string;
  doc: string;
  fields: Record<string, string>;
  customerId?: number;
  editable: boolean;
  canInitiate: boolean;
};

type Notice = {
  success: (text: string) => void;
  warning: (text: string) => void;
  error: (text: string) => void;
};

function formatTime(value?: string | null) {
  if (!value) return "—";
  const match = value.match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/);
  return match ? `${match[1]} ${match[2]}` : value;
}

function formatNow() {
  const date = new Date();
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function textOf(fields: Record<string, string>, field: string) {
  return (fields[field] ?? "").trim();
}

function fieldsFromRequirement(row: RequirementView): Record<string, string> {
  const cycle = [row.resource_start_date, row.resource_end_date]
    .filter(Boolean)
    .join(" ~ ");
  return {
    项目需求标识: `REQ-${row.id}`,
    项目名称: row.name ?? "",
    业务类型: row.business_type ?? "",
    客户: row.customer_name ?? "",
    计价方式: row.pricing_method ?? "",
    密级: row.confidentiality_level ?? "",
    业务标签: row.business_tags ?? "",
    垂类知识: row.domain_knowledge ?? "",
    语言能力: row.languages ?? "",
    平台工具能力: row.tool_capabilities ?? "",
    规则文档: row.rule_document_url ?? "",
    抢单截至时间: row.claim_deadline ?? "",
    标注人员画像: row.personnel_profile ?? "",
    需求人数: row.headcount == null ? "" : String(row.headcount),
    人力等级: row.personnel_level ?? "",
    期望城市: row.expected_city ?? "",
    资源使用周期: cycle,
    目标人效果: row.target_efficiency ?? "",
    目标准确率: row.target_accuracy ?? "",
    是否接受兼职作业:
      row.accepts_part_time == null ? "" : row.accepts_part_time ? "是" : "否",
    每日工作时长: row.daily_hours ?? "",
  };
}

function fieldsFromProject(row: Schema["ProjectOut"]): Record<string, string> {
  const fields = Object.fromEntries(
    FIELD_GROUPS.flat().map((field) => [field, ""]),
  );
  fields["项目需求标识"] = row.requirement_id ? `REQ-${row.requirement_id}` : "";
  fields["项目名称"] = row.project_name ?? "";
  fields["业务类型"] = row.business_type ?? "";
  fields["客户"] = row.customer_name ?? "";
  fields["密级"] = row.confidentiality_level ?? "";
  fields["规则文档"] = safeLink(row.management_document_url)
    ? row.management_document_url
    : "";
  return fields;
}

function statusColor(status: string) {
  if (status === "可承接") return "blue";
  if (["已承接", "已结项", "项目结束"].includes(status)) return "green";
  if (status === "待确认") return "orange";
  return "purple";
}

function requirementStatus(status: string) {
  if (status === "AVAILABLE") return "可承接";
  if (status === "CLAIMED") return "已承接";
  return projectStatusLabel(status);
}

function invalidOptional(fields: Record<string, string>) {
  const headcount = textOf(fields, "需求人数");
  if (headcount && !/^[1-9]\d*$/.test(headcount)) return "需求人数需要是正整数";
  const deadline = textOf(fields, "抢单截至时间");
  if (deadline && !dateOrNull(deadline)) return "抢单截至时间需要是 YYYY-MM-DD";
  const cycle = textOf(fields, "资源使用周期");
  if (cycle && !rangeOrNull(cycle).start) {
    return "资源使用周期需要是 YYYY-MM-DD ~ YYYY-MM-DD";
  }
  const doc = textOf(fields, "规则文档");
  if (doc && !safeLink(doc)) return "规则文档需要是 http 或 https 链接";
  const partTime = textOf(fields, "是否接受兼职作业");
  if (partTime && partTime !== "是" && partTime !== "否") {
    return "是否接受兼职作业请填写是或否";
  }
  return "";
}

function toInput(
  draft: RequirementDraft & { customerId: number },
): Schema["RequirementInput"] & { source_text: string } {
  const range = rangeOrNull(textOf(draft.fields, "资源使用周期"));
  const headcount = textOf(draft.fields, "需求人数");
  const partTime = textOf(draft.fields, "是否接受兼职作业");
  const doc = textOf(draft.fields, "规则文档");
  return {
    name: textOf(draft.fields, "项目名称"),
    customer_id: draft.customerId,
    business_type: textOf(draft.fields, "业务类型"),
    pricing_method: textOf(draft.fields, "计价方式"),
    confidentiality_level: textOf(draft.fields, "密级"),
    business_tags: textOf(draft.fields, "业务标签"),
    domain_knowledge: textOf(draft.fields, "垂类知识"),
    languages: textOf(draft.fields, "语言能力"),
    tool_capabilities: textOf(draft.fields, "平台工具能力"),
    rule_document_url: safeLink(doc) ? doc : "",
    claim_deadline: dateOrNull(textOf(draft.fields, "抢单截至时间")),
    personnel_profile: textOf(draft.fields, "标注人员画像"),
    headcount: headcount ? Number(headcount) : null,
    personnel_level: textOf(draft.fields, "人力等级"),
    expected_city: textOf(draft.fields, "期望城市"),
    resource_start_date: range.start,
    resource_end_date: range.end,
    target_efficiency: textOf(draft.fields, "目标人效果"),
    target_accuracy: textOf(draft.fields, "目标准确率"),
    accepts_part_time: partTime === "是" ? true : partTime === "否" ? false : null,
    daily_hours: textOf(draft.fields, "每日工作时长"),
    source_text: draft.summary,
  };
}

function customerNameFromLabel(label: string) {
  const parts = label.split(" · ");
  return (parts.length > 1 ? parts.slice(1).join(" · ") : label).trim();
}

async function matchCustomer(name: string) {
  const trimmed = name.trim();
  if (!trimmed) return undefined;
  try {
    const page = await options(
      "customers",
      { search: trimmed, offset: 0, limit: 20 },
      new AbortController().signal,
    );
    const exact = page.items.find((item) => {
      const label = item.label ?? "";
      return label === trimmed || label.endsWith(` · ${trimmed}`);
    });
    return (
      exact ?? page.items.find((item) => (item.label ?? "").includes(trimmed))
    )?.id;
  } catch {
    return undefined;
  }
}

function downloadCsv(filename: string, rows: string[][]) {
  const csv = rows
    .map((row) =>
      row
        .map((value) => `"${String(value ?? "").replace(/"/g, '""')}"`)
        .join(","),
    )
    .join("\n");
  const blob = new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

function StatusTag({ status }: { status: string }) {
  return <Tag color={statusColor(status)}>{status}</Tag>;
}

function RequiredState({ fields }: { fields: Record<string, string> }) {
  return (
    <Space size={4} wrap>
      {REQUIRED_FIELDS.map((field) => {
        const ready = Boolean(textOf(fields, field));
        return (
          <Tag key={field} color={ready ? "success" : "error"}>
            {field}
            {ready ? " · 已识别" : " · 待补充"}
          </Tag>
        );
      })}
    </Space>
  );
}

function FieldGrid({
  values,
  editable,
  customerId,
  onChange,
  onCustomer,
}: {
  values: Record<string, string>;
  editable: boolean;
  customerId?: number;
  onChange: (field: string, value: string) => void;
  onCustomer: (value: number | undefined) => void;
}) {
  return (
    <div className="requirements-field-grid">
      {FIELD_GROUPS.map((group) => (
        <div className="requirements-field-group" key={group.join()}>
          {group.map((field) => {
            const value = values[field] || "";
            return (
              <div className="requirements-field" key={field}>
                <span>
                  {field}
                  {(REQUIRED_FIELDS as readonly string[]).includes(field) && <b>*</b>}
                </span>
                {editable && field !== "项目需求标识" ? (
                  field === "客户" ? (
                    <div>
                      <Input
                        value={value}
                        placeholder="原文未识别，待补充"
                        onChange={(event) => {
                          onChange(field, event.target.value);
                          onCustomer(undefined);
                        }}
                      />
                      <RemoteSelect
                        kind="customers"
                        value={customerId}
                        initialLabel={value || undefined}
                        onChange={(id, label) => {
                          onCustomer(id);
                          const name = label ? customerNameFromLabel(label) : "";
                          if (id && name) onChange(field, name);
                        }}
                      />
                    </div>
                  ) : (
                    <Input
                      value={value}
                      placeholder="原文未识别，待补充"
                      onChange={(event) => onChange(field, event.target.value)}
                    />
                  )
                ) : (
                  <strong className={value ? undefined : "is-empty"}>
                    {value || "待补充 / 待确认"}
                  </strong>
                )}
              </div>
            );
          })}
        </div>
      ))}
    </div>
  );
}

function DetailDrawer({
  record,
  error,
  publishing,
  claiming,
  onClose,
  onSave,
  onConfirm,
  onClaim,
}: {
  record: RequirementDraft | null;
  error?: string;
  publishing: boolean;
  claiming: boolean;
  onClose: () => void;
  onSave: (record: RequirementDraft) => void;
  onConfirm: (record: RequirementDraft) => void;
  onClaim: (record: RequirementDraft) => void;
}) {
  const [values, setValues] = useState(record?.fields ?? {});
  const [customerPick, setCustomerPick] = useState<number | null>();
  if (!record) return null;
  const customerId =
    customerPick === undefined ? record.customerId : (customerPick ?? undefined);
  const current = { ...record, fields: values, customerId };
  const doc = textOf(values, "规则文档") || record.doc;
  return (
    <Drawer
      title={
        <div>
          <div className="drawer-kicker">需求详情 · {record.key}</div>
          <h2 className="drawer-title">{textOf(values, "项目名称") || "需求详情"}</h2>
        </div>
      }
      size={720}
      open
      onClose={onClose}
      extra={
        <Space>
          {record.editable && (
            <Button
              icon={<CheckCircleOutlined />}
              onClick={() => onSave(current)}
            >
              保存补充
            </Button>
          )}
          {record.editable && (
            <Button
              type="primary"
              icon={<SendOutlined />}
              loading={publishing}
              onClick={() => onConfirm(current)}
            >
              确认并发布
            </Button>
          )}
          {record.canInitiate && (
            <Button
              type="primary"
              icon={<SendOutlined />}
              loading={claiming}
              onClick={() => onClaim(current)}
            >
              发起立项申请
            </Button>
          )}
        </Space>
      }
    >
      <div className="drawer-meta">
        <StatusTag status={record.statusLabel} />
        <span>创建人：—</span>
        <span>创建时间：{record.createdAt}</span>
      </div>
      <Card
        size="small"
        className="source-card"
        variant="borderless"
        title={
          <span>
            <BulbOutlined /> Agent 识别结果
          </span>
        }
      >
        <p>Agent仅识别原始文字中明确存在的信息；空字段不会自动猜测或补全。</p>
        <RequiredState fields={values} />
      </Card>
      {error && <Alert type="error" title={error} />}
      <section className="drawer-section">
        <div className="drawer-section-heading">
          <h3>项目需求表字段</h3>
          <span>
            {record.editable ? "PMO 确认并补充结构化字段" : "完整字段只读展示"}
          </span>
        </div>
        <FieldGrid
          values={values}
          editable={record.editable}
          customerId={customerId}
          onChange={(field, value) =>
            setValues((currentValues) => ({ ...currentValues, [field]: value }))
          }
          onCustomer={(id) => setCustomerPick(id ?? null)}
        />
      </section>
      <section className="drawer-section">
        <div className="drawer-section-heading">
          <h3>原始需求文字</h3>
          <span>只读留痕</span>
        </div>
        <div className="raw-requirement">
          {record.summary || "暂无原始需求文字"}
        </div>
      </section>
      <section className="drawer-section">
        <div className="drawer-section-heading">
          <h3>文档链接</h3>
        </div>
        {safeLink(doc) ? (
          <a href={doc} target="_blank" rel="noreferrer">
            打开原始需求文档
          </a>
        ) : (
          <span className="empty-copy">暂无文档链接</span>
        )}
      </section>
      {record.editable && !customerId && (
        <p className="empty-copy">请选择客户主数据，识别出的名称不会自动创建客户。</p>
      )}
    </Drawer>
  );
}

function NewRequirementModal({
  open,
  onClose,
  onRecognize,
}: {
  open: boolean;
  onClose: () => void;
  onRecognize: (text: string) => void;
}) {
  const [text, setText] = useState("");
  return (
    <Modal
      title={
        <span>
          <FileAddOutlined /> 新建需求 · 原文识别
        </span>
      }
      open={open}
      onCancel={onClose}
      width={720}
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button
            type="primary"
            icon={<BulbOutlined />}
            onClick={() => {
              onRecognize(text);
              setText("");
            }}
          >
            开始识别
          </Button>
        </Space>
      }
    >
      <div className="new-demand-intro">
        第一步：粘贴客户原始需求。Agent 将按照项目需求表识别所有可确认字段，完成后由 PMO
        在详情中确认和补充。
      </div>
      <Input.TextArea
        rows={9}
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder="请粘贴或填写原始需求文字……"
      />
      <div className="new-demand-hint">
        <BulbOutlined />
        必填字段：项目名称、业务类型、客户。必须由 Agent
        识别到或由 PMO 补充后，才可以确认发布；计价方式属于普通需求字段，不作为发布阻断条件。
      </div>
    </Modal>
  );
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
  return (
    <Form
      layout="vertical"
      initialValues={current}
      onFinish={(values: Record<string, unknown>) => {
        const body = {
          ...pickFields(
            requirementGroups.flatMap((group) => group.fields),
            values,
          ),
          customer_id: current?.customer_id ?? values.customer_id,
        } as Schema["RequirementInput"];
        void mutation.run(() => api.saveRequirement(body, current), onSaved);
      }}
    >
      <Alert
        type="info"
        title="发布必填字段是项目名称、业务类型和客户。计价方式不作为发布阻断条件。客户在创建后不可修改。密级仅作为资料标记；效率、准确率与工时按业务描述填写。"
      />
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
        <section key={group.title}>
          <Divider titlePlacement="left">{group.title}</Divider>
          <FieldInputs fields={group.fields} />
        </section>
      ))}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Button
        type="primary"
        htmlType="submit"
        loading={mutation.pending}
        disabled={
          !!mutation.error &&
          "status" in mutation.error &&
          mutation.error.status === 409
        }
      >
        {current ? "保存需求" : "创建需求"}
      </Button>
    </Form>
  );
}
export function RequirementCreate({
  navigate,
}: {
  navigate: (path: string) => void;
}) {
  return (
    <ObjectDetailPage
      title="创建需求"
      actions={
        <Button onClick={() => navigate("/requirements")}>返回需求列表</Button>
      }
    >
      <RequirementForm onSaved={(row) => navigate(`/requirements/${row.id}`)} />
    </ObjectDetailPage>
  );
}
export function RequirementDetail({
  id,
  navigate,
  readOnly = false,
}: {
  id: number;
  navigate: (path: string) => void;
  readOnly?: boolean;
}) {
  const loader = useCallback(
    (signal: AbortSignal) => api.requirement(id, signal),
    [id],
  );
  const state = useResource(loader);
  const [editing, setEditing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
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
      description={`需求版本 ${row.version} · 客户编号 ${row.customer_id}`}
      actions={
        <Space>
          <Button onClick={() => navigate("/requirements")}>
            返回需求列表
          </Button>
          <Button onClick={refresh}>刷新需求</Button>
          {row.status !== "AVAILABLE" && row.status !== "CLAIMED" && (
            <Button
              loading={submitting}
              onClick={async () => {
                setSubmitting(true);
                try {
                  await api.submitRequirement(row.id, row.version);
                  refresh();
                } finally {
                  setSubmitting(false);
                }
              }}
            >
              确认发布
            </Button>
          )}
          {!readOnly && (
            <Button onClick={() => setEditing(!editing)}>
              {editing ? "取消编辑" : "编辑需求"}
            </Button>
          )}
        </Space>
      }
    >
      {editing ? (
        <RequirementForm
          key={row.version}
          current={row}
          onSaved={refresh}
          onDenied={state.deny}
        />
      ) : (
        requirementGroups.map((group) => (
          <section key={group.title}>
            <Divider titlePlacement="left">{group.title}</Divider>
            <FieldDetails fields={group.fields} values={row} />
          </section>
        ))
      )}
    </ObjectDetailPage>
  );
}

function AvailablePanel({
  title,
  rows,
  total,
  page,
  search,
  showNew,
  onSearch,
  onPage,
  onOpen,
  onNew,
  state,
}: {
  title: string;
  rows: RequirementView[];
  total: number;
  page: number;
  search: string;
  showNew: boolean;
  onSearch: (value: string) => void;
  onPage: (page: number) => void;
  onOpen: (row: RequirementView) => void;
  onNew: () => void;
  state: { data?: unknown; error?: Error; reload: () => void };
}) {
  const [searchInput, setSearchInput] = useState(search);
  return (
    <>
      <div className="requirements-toolbar">
        <div>
          <p className="eyebrow">项目 · 需求接入</p>
          <h1>{title}</h1>
          <p className="subtitle">
            查看已完成 PMO 确认和必填字段校验、等待项目经理承接的需求。
          </p>
        </div>
        {showNew && (
          <Button type="primary" icon={<PlusOutlined />} onClick={onNew}>
            新建需求
          </Button>
        )}
      </div>
      <Card className="requirements-card" variant="borderless">
        <div className="list-summary">
          <span>
            <strong>{total}</strong> 条可承接需求
          </span>
          <Space>
            <Input
              prefix={<SearchOutlined />}
              placeholder="搜索项目名称 / 编号"
              style={{ width: 230 }}
              value={searchInput}
              allowClear
              onChange={(event) => {
                const value = event.target.value;
                setSearchInput(value);
                if (!value && search) onSearch("");
              }}
              onPressEnter={() => onSearch(searchInput.trim())}
            />
            <Button icon={<FilterOutlined />}>筛选</Button>
          </Space>
        </div>
        {!state.data ? (
          <ResourceState error={state.error} reload={state.reload} />
        ) : (
          <Table
            rowKey="id"
            columns={[
              {
                title: "项目名称",
                dataIndex: "name",
                render: (value: string, row: RequirementView) => (
                  <button
                    type="button"
                    className="table-link"
                    onClick={(event) => {
                      event.stopPropagation();
                      onOpen(row);
                    }}
                  >
                    {value || "待补充项目名称"}
                  </button>
                ),
              },
              {
                title: "业务类型",
                dataIndex: "business_type",
                render: (value: string) => value || "—",
              },
              {
                title: "客户",
                render: (_: unknown, row: RequirementView) =>
                  row.customer_name || "—",
              },
              {
                title: "计价方式",
                dataIndex: "pricing_method",
                render: (value: string) => value || "—",
              },
              {
                title: "需求描述摘要",
                ellipsis: true,
                render: (_: unknown, row: RequirementView) =>
                  row.source_text || "—",
              },
              {
                title: "创建时间",
                render: (_: unknown, row: RequirementView) =>
                  formatTime(row.created_at),
              },
              {
                title: "当前状态",
                render: () => <StatusTag status="可承接" />,
              },
              {
                title: "承接状态",
                render: () => <Tag>未承接</Tag>,
              },
            ]}
            dataSource={rows}
            pagination={{
              current: page,
              pageSize: PAGE_SIZE,
              total,
              showSizeChanger: false,
              onChange: onPage,
            }}
            locale={{ emptyText: <Empty description="暂无可承接需求" /> }}
            scroll={{ x: 1100 }}
            onRow={(row) => ({ onClick: () => onOpen(row) })}
          />
        )}
      </Card>
    </>
  );
}

function HistoryPanel({
  rows,
  total,
  page,
  search,
  lifecycle,
  onSearch,
  onPage,
  onLifecycle,
  onOpen,
  notice,
  state,
}: {
  rows: Schema["ProjectOut"][];
  total: number;
  page: number;
  search: string;
  lifecycle: string;
  onSearch: (value: string) => void;
  onPage: (page: number) => void;
  onLifecycle: (value: string) => void;
  onOpen: (row: Schema["ProjectOut"]) => void;
  notice: Notice;
  state: { data?: unknown; error?: Error; reload: () => void };
}) {
  const [searchInput, setSearchInput] = useState(search);
  const [selected, setSelected] = useState<number[]>([]);
  const exportRows = () => {
    const picked = rows.filter(
      (item) => !selected.length || selected.includes(item.project_id),
    );
    const headers = [
      "项目需求标识",
      "项目名称",
      "业务类型",
      "客户",
      "计价方式",
      "项目编号",
      "PM",
      "发起立项时间",
      "当前项目状态",
      "最近更新时间",
    ];
    downloadCsv("MMOS-已承接项目记录.csv", [
      headers,
      ...picked.map((item) => [
        item.requirement_id ? `REQ-${item.requirement_id}` : "",
        item.project_name,
        item.business_type,
        item.customer_name,
        "",
        item.project_code,
        item.pm_name,
        formatTime(item.created_at),
        projectStatusLabel(item.status),
        formatTime(item.updated_at),
      ]),
    ]);
    notice.success(`已导出 ${picked.length} 条已承接项目记录`);
  };
  return (
    <>
      <div className="requirements-toolbar">
        <div>
          <p className="eyebrow">项目 · 需求接入</p>
          <h1>已承接项目记录</h1>
          <p className="subtitle">
            所有已发起立项的项目需求，支持追溯、批量管理和导出。
          </p>
        </div>
        <Button type="primary" icon={<DownloadOutlined />} onClick={exportRows}>
          批量导出{selected.length ? ` (${selected.length})` : ""}
        </Button>
      </div>
      <Card className="requirements-card" variant="borderless">
        <div className="list-summary">
          <span>
            <strong>{total}</strong> 条已承接项目记录
          </span>
          <Space>
            <Input
              prefix={<SearchOutlined />}
              placeholder="搜索项目名称 / 项目编号"
              style={{ width: 230 }}
              value={searchInput}
              allowClear
              onChange={(event) => {
                const value = event.target.value;
                setSearchInput(value);
                if (!value && search) onSearch("");
              }}
              onPressEnter={() => onSearch(searchInput.trim())}
            />
            <Select
              value={lifecycle}
              style={{ width: 140 }}
              onChange={onLifecycle}
              options={[
                { value: "", label: "全部项目状态" },
                { value: "open", label: "进行中" },
                { value: "closed", label: "已结束" },
              ]}
            />
          </Space>
        </div>
        {!state.data ? (
          <ResourceState error={state.error} reload={state.reload} />
        ) : (
          <Table
            rowKey="project_id"
            rowSelection={{
              selectedRowKeys: selected,
              onChange: (keys) => setSelected(keys.map(Number)),
            }}
            columns={[
              {
                title: "项目名称",
                dataIndex: "project_name",
                render: (value: string, row: Schema["ProjectOut"]) => (
                  <button
                    type="button"
                    className="table-link"
                    onClick={(event) => {
                      event.stopPropagation();
                      onOpen(row);
                    }}
                  >
                    {value}
                  </button>
                ),
              },
              { title: "项目编号", dataIndex: "project_code" },
              { title: "客户", dataIndex: "customer_name" },
              { title: "PM", dataIndex: "pm_name" },
              {
                title: "发起立项时间",
                render: (_: unknown, row: Schema["ProjectOut"]) =>
                  formatTime(row.created_at),
              },
              {
                title: "当前项目状态",
                render: (_: unknown, row: Schema["ProjectOut"]) => (
                  <StatusTag status={projectStatusLabel(row.status)} />
                ),
              },
              {
                title: "最近更新时间",
                render: (_: unknown, row: Schema["ProjectOut"]) =>
                  formatTime(row.updated_at),
              },
            ]}
            dataSource={rows}
            pagination={{
              current: page,
              pageSize: PAGE_SIZE,
              total,
              showSizeChanger: false,
              onChange: onPage,
            }}
            locale={{ emptyText: <Empty description="暂无已承接项目记录" /> }}
            scroll={{ x: 1050 }}
            onRow={(row) => ({
              onClick: (event) => {
                const target = event.target as HTMLElement;
                if (
                  target.closest(
                    "button, a, input, .ant-checkbox, .ant-table-selection-column",
                  )
                ) {
                  return;
                }
                onOpen(row);
              },
            })}
          />
        )}
      </Card>
    </>
  );
}

export function RequirementsList({
  navigate,
  readOnly = false,
  title = "可承接需求",
  availableOnly = false,
  canClaim = true,
}: {
  navigate: (path: string) => void;
  readOnly?: boolean;
  title?: string;
  availableOnly?: boolean;
  canClaim?: boolean;
}) {
  const { message } = App.useApp();
  const notice: Notice = {
    success: (text) => message.success?.(text),
    warning: (text) => message.warning?.(text),
    error: (text) => message.error?.(text),
  };
  const [activeTab, setActiveTab] = useState("available");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [historySearch, setHistorySearch] = useState("");
  const [historyPage, setHistoryPage] = useState(1);
  const [lifecycle, setLifecycle] = useState("");
  const [newOpen, setNewOpen] = useState(false);
  const [draft, setDraft] = useState<RequirementDraft | null>(null);
  const [publishError, setPublishError] = useState("");
  const publishMutation = useMutation();
  const claimMutation = useMutation();
  const availableLoader = useCallback(
    (signal: AbortSignal) =>
      (availableOnly ? api.availableRequirements : api.requirements)(
        {
          search,
          offset: (page - 1) * PAGE_SIZE,
          limit: PAGE_SIZE,
          ...(availableOnly ? {} : { status: "AVAILABLE" }),
        },
        signal,
      ),
    [availableOnly, search, page],
  );
  const availableState = useResource(availableLoader);
  const historyLoader = useCallback(
    (signal: AbortSignal): Promise<Schema["ProjectPage"]> => {
      if (availableOnly) return Promise.resolve({ count: 0, items: [] });
      return api.projects(
        {
          search: historySearch,
          offset: (historyPage - 1) * PAGE_SIZE,
          limit: PAGE_SIZE,
          ...(lifecycle ? { lifecycle } : {}),
        },
        signal,
      );
    },
    [availableOnly, historySearch, historyPage, lifecycle],
  );
  const historyState = useResource(historyLoader);
  const availableRows = (
    (availableState.data?.items ?? []) as RequirementView[]
  ).filter((row) => row.status === "AVAILABLE");
  const availableTotal =
    availableRows.length === (availableState.data?.items.length ?? 0)
      ? (availableState.data?.count ?? availableRows.length)
      : availableRows.length;
  const historyRows = (historyState.data?.items ?? []).filter(
    (row) => typeof row.project_id === "number",
  );
  const historyTotal =
    historyRows.length === (historyState.data?.items.length ?? 0)
      ? (historyState.data?.count ?? historyRows.length)
      : historyRows.length;

  const openRequirement = (row: RequirementView) => {
    const doc = row.rule_document_url ?? "";
    setPublishError("");
    setDraft({
      key: `REQ-${row.id}`,
      id: row.id,
      version: row.version,
      statusLabel: requirementStatus(row.status),
      createdAt: formatTime(row.created_at),
      summary: row.source_text ?? "",
      doc: safeLink(doc) ? doc : "",
      fields: fieldsFromRequirement(row),
      customerId: row.customer_id ?? undefined,
      editable: false,
      canInitiate: availableOnly && canClaim && row.status === "AVAILABLE",
    });
  };
  const openProject = (row: Schema["ProjectOut"]) => {
    setPublishError("");
    setDraft({
      key: row.requirement_id ? `REQ-${row.requirement_id}` : row.project_code,
      statusLabel: projectStatusLabel(row.status),
      createdAt: formatTime(row.created_at),
      summary: row.purpose ?? "",
      doc: safeLink(row.management_document_url)
        ? row.management_document_url
        : "",
      fields: fieldsFromProject(row),
      customerId: row.customer_id,
      editable: false,
      canInitiate: false,
    });
  };
  const recognize = (text: string) => {
    if (!text.trim()) {
      notice.warning("请先填写原始需求文字");
      return;
    }
    const recognized = recognizeRequirement(text);
    const next: RequirementDraft = {
      key: recognized.key,
      statusLabel: "待PMO确认",
      createdAt: formatNow(),
      summary: recognized.summary,
      doc: safeLink(recognized.doc) ? recognized.doc : "",
      fields: recognized.fields,
      editable: true,
      canInitiate: false,
    };
    setPublishError("");
    setNewOpen(false);
    setDraft(next);
    notice.success("原始需求已识别，请由 PMO 确认并补充字段");
    void matchCustomer(recognized.fields["客户"] ?? "").then((customerId) => {
      if (!customerId) return;
      setDraft((current) =>
        current?.key === recognized.key ? { ...current, customerId } : current,
      );
    });
  };
  const publish = (next: RequirementDraft) => {
    const missing = REQUIRED_FIELDS.filter((field) => {
      if (field === "客户") return !next.customerId && !textOf(next.fields, "客户");
      return !textOf(next.fields, field);
    });
    if (missing.length) {
      const text = `请先补充必填字段：${missing.join("、")}`;
      setPublishError(text);
      notice.error(text);
      return;
    }
    const invalid = invalidOptional(next.fields);
    if (invalid) {
      setPublishError(invalid);
      notice.error(invalid);
      return;
    }
    setPublishError("");
    void publishMutation.run(async () => {
      const customerId =
        next.customerId ?? (await matchCustomer(textOf(next.fields, "客户")));
      if (!customerId) {
        throw new Error(
          "请在客户字段下方选择已有客户。只填写名称不会自动创建客户。",
        );
      }
      const saved = await api.saveRequirement(toInput({ ...next, customerId }));
      const published = await api.submitRequirement(saved.id, saved.version);
      if (published.status !== "AVAILABLE") {
        throw new Error(
          "需求仍缺少项目名称、业务类型或客户，未发布到可承接列表。",
        );
      }
      return published;
    }, () => {
      notice.success("需求已确认并发布到可承接需求列表");
      setDraft(null);
      setActiveTab("available");
      setPage(1);
      availableState.reload();
    });
  };
  const claim = (next: RequirementDraft) => {
    if (!next.id || !next.version) return;
    void claimMutation.run(
      () =>
        api.claimRequirement(
          next.id as number,
          next.version as number,
          `claim-${next.id}-${Date.now()}`,
        ),
      (application) => navigate(`/applications/${application.id}`),
    );
  };
  const available = (
    <AvailablePanel
      title={title}
      rows={availableRows}
      total={availableTotal}
      page={page}
      search={search}
      showNew={!readOnly && !availableOnly}
      onSearch={(value) => {
        setSearch(value);
        setPage(1);
      }}
      onPage={setPage}
      onOpen={openRequirement}
      onNew={() => setNewOpen(true)}
      state={availableState}
    />
  );
  const drawerError = publishError || publishMutation.error?.message;
  return (
    <div className="requirements-page">
      {availableOnly ? (
        available
      ) : (
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          className="requirements-tabs"
          items={[
            {
              key: "available",
              label: (
                <span>
                  <FileDoneOutlined /> 可承接需求 <em>{availableTotal}</em>
                </span>
              ),
              children: available,
            },
            {
              key: "history",
              label: (
                <span>
                  <HistoryOutlined /> 已承接项目记录 <em>{historyTotal}</em>
                </span>
              ),
              children: (
                <HistoryPanel
                  rows={historyRows}
                  total={historyTotal}
                  page={historyPage}
                  search={historySearch}
                  lifecycle={lifecycle}
                  onSearch={(value) => {
                    setHistorySearch(value);
                    setHistoryPage(1);
                  }}
                  onPage={setHistoryPage}
                  onLifecycle={(value) => {
                    setLifecycle(value);
                    setHistoryPage(1);
                  }}
                  onOpen={openProject}
                  notice={notice}
                  state={historyState}
                />
              ),
            },
          ]}
        />
      )}
      {!availableOnly && (
        <NewRequirementModal
          open={newOpen}
          onClose={() => setNewOpen(false)}
          onRecognize={recognize}
        />
      )}
      <DetailDrawer
        key={draft?.key ?? "closed"}
        record={draft}
        error={
          drawerError ||
          (claimMutation.error ? claimMutation.error.message : undefined)
        }
        publishing={publishMutation.pending}
        claiming={claimMutation.pending}
        onClose={() => {
          setDraft(null);
          setPublishError("");
        }}
        onSave={(next) => {
          setDraft(next);
          notice.success("需求补充内容已保存");
        }}
        onConfirm={publish}
        onClaim={claim}
      />
    </div>
  );
}
