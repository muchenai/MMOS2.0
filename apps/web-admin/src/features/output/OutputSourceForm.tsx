import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import {
  Alert,
  App,
  Button,
  Checkbox,
  Descriptions,
  Form,
  Input,
  Popconfirm,
  Select,
  Space,
  Tag,
  Tabs,
} from "antd";
import type { Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ApiError } from "../projects/api";
import { outputApi, sourceStatus, type OutputConfig } from "./api";
import { outputError, outputSourceError } from "./presentation";
import "./output-source-form.css";
export type OutputSourceDraft = { getDraft: () => Promise<Schema["OutputConfigurationInput"] | null>; refreshVersion: () => Promise<void> };
const selectionPrompt = "请选择子表或视图";
type SourceChoice = { label: string; value: string };

function chosenSource(choices: SourceChoice[], source: string, manual?: string) {
  return manual ?? choices.find(choice => choice.value === source)?.value
    ?? (choices.length === 1 ? choices[0].value : undefined);
}

function sourceFingerprint(values: { kind?: unknown; table_url?: unknown; file_id?: unknown; sheet_name?: unknown }, mapping: Record<string, string>, selected?: string) {
  const kind = values.kind === "FILE" ? "FILE" : "FEISHU";
  return JSON.stringify({
    kind,
    table_url: kind === "FEISHU" ? String(selected || values.table_url || "").trim() : "",
    file_id: kind === "FILE" ? Number(values.file_id) || null : null,
    sheet_name: kind === "FILE" ? String(values.sheet_name || "").trim() : "",
    mapping: Object.entries(mapping).sort(([left], [right]) => left.localeCompare(right)),
  });
}
export function OutputBasisNote({ config }: { config: OutputConfig }) {
  return <Descriptions size="small" column={1} items={[{
    key: "quantity-basis",
    label: "产量统计口径",
    children: `${config.quantity_basis === "EFFECTIVE" ? "有效产量" : "产出量"}。人效按同一工作类型的有效产量合计 ÷ 出勤工时合计计算。`,
  }]} />;
}

export function OutputSourceSummary({ config, showBasis = true }: { config: OutputConfig; showBasis?: boolean }) {
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {showBasis && <OutputBasisNote config={config} />}
      <Descriptions
        size="small"
        column={1}
        items={[
          {
            key: "status",
            label: "来源状态",
            children: (
              <Tag
                color={
                  config.status === "CONFIGURED"
                    ? "success"
                    : config.status === "NEEDS_VALIDATION"
                      ? "warning"
                      : "default"
                }
              >
                {sourceStatus[config.status] || "未配置"}
              </Tag>
            ),
          },
          {
            key: "source",
            label: "产出来源",
            children: (
              <span style={{ overflowWrap: "anywhere" }}>
                {config.kind === "FILE"
                  ? config.file_name || "未选择文件"
                  : config.table_url || "未配置"}
              </span>
            ),
          },
          {
            key: "validation",
            label: "保存时校验",
            children: config.validated_at
              ? new Date(config.validated_at).toLocaleString()
              : "尚未校验",
          },
          {
            key: "present",
            label: "已有列",
            children: config.present_columns?.join("、") || "—",
          },
          {
            key: "mapping",
            label: "字段映射",
            children:
              Object.entries(config.field_mapping || {})
                .map(([target, actual]) => `${target} ← ${actual}`)
                .join("；") || "使用标准原名列",
          },
          {
            key: "missing",
            label: "缺失列",
            children: config.missing_columns?.join("、") || "—",
          },
        ]}
      />
      {config.schema_status === "FAILED" && <Alert type="error" showIcon title="最近采集的字段校验失败，历史产出已保留" description={outputError(config.schema_error_code)} />}
      {Boolean(config.missing_columns?.length) && (
        <Alert
          type="warning"
          showIcon
          title="来源已保存，部分字段缺失"
          description="缺失字段保持为空，不计为 0。可在来源中补齐后重新保存校验。"
        />
      )}
    </Space>
  );
}
export function OutputSourceForm({
  config,
  onSaved,
  onDenied,
  onPendingChange,
  draftRef,
  onDirtyChange,
  disabled: sourceLocked = false,
  savedConfig,
}: {
  config: OutputConfig;
  onSaved: () => void;
  onDenied: (error: Error) => void;
  onPendingChange?: (pending: boolean) => void;
  draftRef?: Ref<OutputSourceDraft>;
  onDirtyChange?: (dirty: boolean) => void;
  disabled?: boolean;
  savedConfig?: OutputConfig;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const kind = Form.useWatch("kind", form);
  const watchedValues = Form.useWatch([], { form, preserve: true });
  const [preview, setPreview] = useState<Schema["OutputMappingPreview"]>();
  const [tab, setTab] = useState("source");
  const previewPanel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (preview && !savedConfig) previewPanel.current?.scrollIntoView?.({ block: "nearest" });
  }, [preview, savedConfig]);
  const [mapping, setMapping] = useState<Record<string, string>>(
    config.field_mapping || {},
  );
  const [version, setVersion] = useState(config.version);
  const [confirmed, setConfirmed] = useState(false);
  const [pending, setPending] = useState(false);
  const [fieldTab, setFieldTab] = useState("unmatched");
  const [showColumnDetails, setShowColumnDetails] = useState(false);
  const [error, setError] = useState<Error>();
  const [filename, setFilename] = useState(config.file_name);
  const [{ options, manual }, setSourceChoices] = useState<{ options: SourceChoice[]; manual?: string }>({ options: [] });
  const selected = chosenSource(options, String(watchedValues?.table_url || "").trim(), manual);
  const dirty = Boolean(watchedValues && sourceFingerprint(watchedValues, mapping, selected) !== sourceFingerprint(config, config.field_mapping || {}));
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  const [resolving, setResolving] = useState(false);
  useEffect(() => { onPendingChange?.(pending || resolving); }, [pending, resolving, onPendingChange]);
  const generation = useRef(0);
  const lock = useRef(false),
    active = useRef(true);
  useEffect(() => {
    active.current = true;
    const clear = () => {
      active.current = false;
      generation.current += 1;
      form.resetFields();
      setSourceChoices({ options: [] });
      setPreview(undefined);
      setMapping({});
      setConfirmed(false);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => {
      active.current = false;
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    };
  }, [form]);
  const fail = (cause: unknown) => {
    if (!active.current) return;
    const failure =
      cause instanceof Error ? cause : new Error("请求失败，请重试");
    if (
      failure instanceof ApiError &&
      [401, 403, 404].includes(failure.status)
    ) {
      active.current = false;
      form.resetFields();
      onDenied(failure);
    } else setError(failure);
  };
  const upload = async (file: File) => {
    if (sourceLocked || lock.current || !config.can_edit || !active.current) return;
    if (!/\.(csv|xlsx)$/i.test(file.name)) {
      setError(new Error("产出文件仅支持 CSV、XLSX"));
      return;
    }
    lock.current = true;
    setPending(true);
    setError(undefined);
    try {
      const data = await outputApi.upload(config.project_id, file);
      if (active.current) {
        form.setFieldValue("file_id", data.file_id);
        setFilename(data.original_name);
        setPreview(undefined);
        setMapping({});
        setConfirmed(false);
      }
    } catch (cause) {
      fail(cause);
    } finally {
      lock.current = false;
      if (active.current) setPending(false);
    }
  };
  const payload = (
    values: Record<string, string | number>,
    resolvedUrl?: string,
  ): Schema["OutputConfigurationInput"] => ({
    version,
    kind: values.kind === "FILE" ? "FILE" : "FEISHU",
    mapping_confirmed: confirmed,
    table_url: resolvedUrl || "",
    file_id: values.kind === "FILE" ? Number(values.file_id) || null : null,
    sheet_name: values.kind === "FILE" ? String(values.sheet_name || "").trim() : "",
    ...(Object.keys(mapping).length
      ? { field_mapping: mapping, mapping_confirmed: confirmed }
      : {}),
  });
  const checkSource = (requestGeneration: number) => {
    if (!active.current || generation.current !== requestGeneration)
      throw new Error("来源已变更，请重新操作");
  };
  const readSelection = async (source: string, requestGeneration: number) => {
    checkSource(requestGeneration);
    const next = await outputApi.sourceOptions(config.project_id, source);
    checkSource(requestGeneration);
    const params = new URL(source).searchParams;
    const sheet = params.get("sheet"), table = params.get("table"), view = params.get("view");
    const matching = next.options.filter(option => {
      if (option.resource_kind === "SHEETS") return option.table_id === sheet;
      return option.view_id === view && (!table || option.table_id === table);
    });
    const linked = matching.length === 1 ? matching[0] : undefined;
    const choices = next.options.map(option => ({
      label: option.label, value: option === linked ? source : option.canonical_url,
    }));
    const kept = choices.some(choice => choice.value === manual) ? manual : undefined;
    const selection = chosenSource(choices, source, kept);
    setSourceChoices({ options: choices, manual: kept });
    if (selected && selected !== selection) {
      setPreview(undefined);
      setMapping({});
      setConfirmed(false);
    }
    if (!choices.length) throw new Error("未找到可选择的子表或视图");
    return selection;
  };
  const resolveSelection = async (values: Record<string, string | number>, requestGeneration: number) => {
    checkSource(requestGeneration);
    if (values.kind !== "FEISHU") return undefined;
    if (selected) return selected;
    if (options.length) throw new Error(selectionPrompt);
    const source = String(values.table_url).trim();
    const params = new URL(source).searchParams;
    if (params.get("sheet") || (params.get("table") && params.get("view"))) return source;
    const selection = await readSelection(source, requestGeneration);
    if (!selection) throw new Error(selectionPrompt);
    return selection;
  };
  const discover = async () => {
    if (sourceLocked || resolving || lock.current || !active.current || !config.can_edit) return;
    const requestGeneration = generation.current;
    lock.current = true;
    setResolving(true);
    setError(undefined);
    try {
      const values = await form.validateFields(["table_url"]);
      await readSelection(String(values.table_url).trim(), requestGeneration);
    } catch (cause) {
      if (generation.current === requestGeneration && !(cause && typeof cause === "object" && "errorFields" in cause)) fail(cause);
    } finally {
      lock.current = false;
      if (active.current) setResolving(false);
    }
  };
  const inspect = async () => {
    if (sourceLocked || resolving || lock.current || !active.current || !config.can_edit) return;
    lock.current = true;
    setPending(true);
    setError(undefined);
    const requestGeneration = generation.current;
    try {
      const values = await form.validateFields();
      const resolvedUrl = await resolveSelection(values, requestGeneration);
      checkSource(requestGeneration);
      if (values.kind === "FILE" && !values.file_id)
        throw new Error("请选择 CSV 或 XLSX 文件");
      const next = await outputApi.preview(config.project_id, payload(values, resolvedUrl));
      if (active.current && generation.current === requestGeneration) {
        setPreview(next);
        setFieldTab("unmatched");
        setShowColumnDetails(false);
        if (savedConfig) setTab("preview");
      }
    } catch (cause) {
      if (generation.current === requestGeneration && !(cause && typeof cause === "object" && "errorFields" in cause))
        fail(cause);
    } finally {
      lock.current = false;
      if (active.current) setPending(false);
    }
  };
  const save = async () => {
    if (sourceLocked || resolving || lock.current || !config.can_edit || !active.current) return;
    const requestGeneration = generation.current;
    lock.current = true;
    setPending(true);
    setError(undefined);
    try {
      const values = await form.validateFields();
      const resolvedUrl = await resolveSelection(values, requestGeneration);
      checkSource(requestGeneration);
      if (values.kind === "FILE" && !values.file_id)
        throw new Error("请选择 CSV 或 XLSX 文件");
      if (Object.keys(mapping).length && !confirmed)
        throw new Error("请确认使用以上字段映射");
      await outputApi.save(config.project_id, payload(values, resolvedUrl));
      if (active.current) {
        void message.success("产出配置已保存");
        onSaved();
      }
    } catch (cause) {
      if (generation.current === requestGeneration && !(cause && typeof cause === "object" && "errorFields" in cause))
        fail(cause);
    } finally {
      lock.current = false;
      if (active.current) setPending(false);
    }
  };
  const refreshVersion = async (propagate = false) => {
    if (sourceLocked || lock.current || !active.current) return;
    lock.current = true;
    setPending(true);
    try {
      const next = await outputApi.config(
        config.project_id,
        new AbortController().signal,
      );
      if (!active.current) return;
      if (!next.can_edit) {
        throw new ApiError(403, "当前项目已无来源维护权限");
      }
      setVersion(next.version);
      setConfirmed(false);
      setError(undefined);
    } catch (cause) {
      fail(cause);
      if (propagate) throw cause;
    } finally {
      lock.current = false;
      if (active.current) setPending(false);
    }
  };
  const disable = async () => {
    if (sourceLocked || lock.current || !active.current || !config.can_edit) return;
    lock.current = true;
    setPending(true);
    setError(undefined);
    try {
      await outputApi.save(config.project_id, {
        version,
        kind: "FEISHU",
        table_url: "",
        file_id: null,
        sheet_name: "",
        mapping_confirmed: false,
      });
      if (active.current) onSaved();
    } catch (cause) {
      fail(cause);
    } finally {
      lock.current = false;
      if (active.current) setPending(false);
    }
  };
  useImperativeHandle(draftRef, () => ({
    refreshVersion: () => refreshVersion(true),
    getDraft: async () => {
      if (!config.can_edit || sourceFingerprint(form.getFieldsValue(), mapping, selected) === sourceFingerprint(config, config.field_mapping || {})) return null;
      if (sourceLocked || !active.current || lock.current || resolving) throw new Error("请等待产出来源处理完成");
      const requestGeneration = generation.current;
      lock.current = true;
      try {
        const values = await form.validateFields();
        const resolvedUrl = await resolveSelection(values, requestGeneration);
        checkSource(requestGeneration);
        if (values.kind === "FILE" && !values.file_id) throw new Error("请选择 CSV 或 XLSX 文件");
        if (Object.keys(mapping).length && !confirmed) throw new Error("请确认使用以上字段映射");
        return payload(values, resolvedUrl);
      } catch (cause) {
        if (generation.current === requestGeneration && !(cause && typeof cause === "object" && "errorFields" in cause)) fail(cause);
        throw cause;
      } finally {
        lock.current = false;
      }
    },
  }));
  const matchedColumns =
    preview?.canonical_columns.filter((target) =>
      preview.actual_columns.includes(mapping[target] || target),
    ) || [];
  const usedColumns = new Set(
    matchedColumns.map((target) => mapping[target] || target),
  );
  const skippedColumns =
    preview?.actual_columns.filter((column) => !usedColumns.has(column)) || [];
  const suggestedMapping = Object.fromEntries(
    Object.entries(preview?.suggested_mapping || {}).filter(
      ([target, source]) => !mapping[target] && !usedColumns.has(source),
    ),
  );
  const normalColumns = matchedColumns.filter(target => !mapping[target] || confirmed);
  const unmatchedColumns = preview?.canonical_columns.filter(target => !normalColumns.includes(target)) || [];
  const pendingColumns = unmatchedColumns.filter(target => mapping[target] || preview?.suggested_mapping[target]);
  let activeFieldTab = fieldTab;
  if (!unmatchedColumns.length) activeFieldTab = "matched";
  else if (!normalColumns.length) activeFieldTab = "unmatched";
  const missingRequiredColumns = preview?.missing_required_columns || [];
  if (!config.can_edit) return <OutputSourceSummary config={config} />;
  const sourceFields = (
    <>
      <Form.Item name="kind" label="来源类型">
        <Select
          options={[
            { value: "FEISHU", label: "飞书表格" },
            { value: "FILE", label: "文件上传" },
          ]}
        />
      </Form.Item>
      {kind !== "FILE" ? (
        <>
        <Form.Item
          name="table_url"
          label="飞书产出表格链接"
          rules={[
            { required: true, message: "请填写来源表格链接" },
            { max: 2000 },
            {
              validator: async (_, value: string) => {
                if (!value) return;
                let url: URL;
                try {
                  url = new URL(value);
                } catch {
                  throw new Error("请输入完整 HTTPS 链接");
                }
                if (url.protocol !== "https:")
                  throw new Error("请输入完整 HTTPS 链接");
              },
            },
          ]}
        >
          <Input autoFocus placeholder="飞书电子表格、多维表格或 Wiki 链接" />
        </Form.Item>
        <Button loading={resolving} onClick={() => void discover()} style={{ marginBottom: 12 }}>读取子表或视图</Button>
        {options.length > 0 && <Form.Item label="选择子表或视图">
          <Select aria-label="选择子表或视图" value={selected} placeholder={selectionPrompt}
            options={options}
            onChange={value => { generation.current += 1; setSourceChoices({ options, manual: value }); setPreview(undefined); setMapping({}); setConfirmed(false); setError(undefined); }} />
        </Form.Item>}
        </>
      ) : (
        <>
          <Form.Item name="file_id" hidden>
            <Input />
          </Form.Item>
          <label htmlFor={`output-file-${config.project_id}`}>产出文件</label>
          <input
            id={`output-file-${config.project_id}`}
            aria-label="上传产出文件"
            type="file"
            accept=".csv,.xlsx"
            disabled={pending || sourceLocked}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void upload(file);
              event.target.value = "";
            }}
          />
          {filename && (
            <div style={{ overflowWrap: "anywhere", marginTop: 8 }}>
              {filename}
            </div>
          )}
          <Form.Item
            name="sheet_name"
            label="Excel 工作表名称"
            extra="多个工作表有数据时须指定名称；CSV 可留空。"
          >
            <Input />
          </Form.Item>
        </>
      )}
      <p className="ant-typography-secondary">保存仅更新来源；采集数据需发起同步。</p>
      <details style={{ marginBottom: 12 }}><summary>读取规则</summary>
        <p>{kind === "FILE"
          ? "文件修改后须重新上传；多工作表须指定名称。"
          : "请核对所选子表或视图，保存后固定绑定。"}</p>
        <p>预览仅校验表头；同步读取完整数据，失败时保留历史记录。</p>
      </details>
    </>
  );
  const previewFields = (
    <>
      {preview && (
        <div ref={previewPanel} className="output-source-preview" aria-live="polite">
          <Alert showIcon type="info"
            title={preview.read_mode === "CALCULATED" ? "公式引用表 · 读取当前子表计算结果" : "字段预览"}
            description={preview.read_mode === "CALCULATED"
              ? "同步时校验完整计算结果，读取失败保留历史记录。"
              : "预览仅校验表头，同步时校验完整数据。"}
            style={{ marginBottom: 12 }} />
          <div className="output-source-preview-summary">
            <div className="output-source-preview-counts"><Tag color="success">已匹配 {normalColumns.length}</Tag><Tag color="processing">待确认 {pendingColumns.length}</Tag><Tag color="warning">缺失 {unmatchedColumns.length - pendingColumns.length}</Tag>{missingRequiredColumns.length > 0 && <Tag color="error">必填缺失 {missingRequiredColumns.length}</Tag>}<Tag>未使用 {skippedColumns.length}</Tag></div>
            <Button type="link" aria-expanded={showColumnDetails} onClick={() => setShowColumnDetails(value => !value)}>{showColumnDetails ? "收起列名详情" : "查看列名详情"}</Button>
          {showColumnDetails && <div>
          <p>实际列：{preview.actual_columns.join("、") || "—"}</p>
          <p>已匹配列：{matchedColumns.join("、") || "—"}</p>
          <p>跳过列：{skippedColumns.join("、") || "—"}</p>
          <p>
            缺失列：
            {preview.canonical_columns
              .filter(
                (target) =>
                  !preview.actual_columns.includes(target) && !mapping[target],
              )
              .join("、") || "—"}
            ；缺失字段保持为空。
          </p>
          </div>}
          </div>
          {missingRequiredColumns.length > 0 && (
            <Alert
              type="warning"
              showIcon
              title="缺少必填字段"
              description={missingRequiredColumns.join("、")}
              style={{ marginBottom: 12 }}
            />
          )}
          {Object.keys(suggestedMapping).length > 0 && (
            <Alert
              type="info"
              showIcon
              title="发现可对应的字段名称"
              description="未映射字段为空，不计为零。"
              action={
                <Button
                  disabled={pending || sourceLocked}
                  onClick={() => {
                    setMapping((current) => ({
                      ...current,
                      ...suggestedMapping,
                    }));
                    setConfirmed(false);
                  }}
                >
                  采用建议映射
                </Button>
              }
              style={{ marginBottom: 12 }}
            />
          )}
          <Tabs
            size="small"
            type="card"
            aria-label="字段匹配状态"
            activeKey={activeFieldTab}
            onChange={setFieldTab}
            destroyOnHidden
            items={[
              { key: "unmatched", name: "未匹配", columns: unmatchedColumns },
              { key: "matched", name: "已匹配", columns: normalColumns },
            ].map(({ key, name, columns }) => ({
              key,
              label: `${name}（${columns.length}）`,
              disabled: columns.length === 0,
              children: columns.length > 0 && (
                <div className="output-source-mapping-scroll">
                  <table className="output-source-mapping" aria-label="字段预览与映射">
                    <thead><tr><th>系统字段</th><th>来源列</th><th>状态</th></tr></thead>
                    <tbody>{columns.map((target) => (
                      <tr key={target}>
                        <th scope="row">
                          {target}
                          {preview.suggested_mapping[target] && (
                            <small style={{ display: "block" }}>
                              建议：{preview.suggested_mapping[target]}
                            </small>
                          )}
                        </th>
                        <td>
                        {preview.actual_columns.includes(target) ? (mapping[target] || target) : <Select
                          aria-label={`字段映射：${target}`}
                          allowClear
                          disabled={sourceLocked || pending}
                          value={mapping[target]}
                          placeholder="不映射，保留缺失值"
                          options={preview.actual_columns
                            .filter((column) => column !== target)
                            .map((column) => ({
                              value: column,
                              label: column,
                              disabled:
                                preview.canonical_columns.includes(column) ||
                                Object.entries(mapping).some(
                                  ([key, value]) => key !== target && value === column,
                                ),
                            }))}
                          onChange={(value) => {
                            setMapping((current) => {
                              const next = { ...current };
                              if (value) next[target] = value;
                              else delete next[target];
                              return next;
                            });
                            setConfirmed(false);
                          }}
                        />}
                        </td>
                        <td><Tag color={normalColumns.includes(target) ? "success" : pendingColumns.includes(target) ? "processing" : "warning"}>{normalColumns.includes(target) ? "已匹配" : pendingColumns.includes(target) ? "待确认映射" : "缺失"}</Tag></td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              ),
            }))}
          />
        </div>
      )}
    </>
  );
  return (
    <Form
      form={form}
      className={savedConfig ? "output-source-form output-source-form--tabs" : "output-source-form"}
      layout="vertical"
      disabled={pending || sourceLocked}
      onValuesChange={() => {
        generation.current += 1;
        setError(undefined);
        setSourceChoices({ options: [] });
        setPreview(undefined);
        setMapping({});
        setConfirmed(false);
      }}
      initialValues={{
        kind: config.kind || "FEISHU",
        table_url: config.table_url,
        file_id: config.file_id,
        sheet_name: config.sheet_name,
      }}
    >
      {savedConfig ? <Tabs activeKey={tab === "preview" && !preview ? "source" : tab} onChange={setTab} items={[
        { key: "source", label: "来源设置", forceRender: true, children: sourceFields },
        { key: "preview", label: "字段预览", disabled: !preview, children: previewFields },
        { key: "saved", label: "已保存配置", children: <OutputSourceSummary config={savedConfig} showBasis={false} /> },
      ]} /> : <>{sourceFields}{previewFields}</>}
      {tab !== "saved" && Object.keys(mapping).length > 0 && (
        <Checkbox
          aria-label="确认使用以上字段映射"
          checked={confirmed}
          onChange={(event) => setConfirmed(event.target.checked)}
        >
          确认使用以上字段映射
        </Checkbox>
      )}
      {error && !(error.message === selectionPrompt && options.length > 1 && !selected) && (
        <Alert
          type="error"
          showIcon
          title={outputSourceError(error.message)}
          action={
            error instanceof ApiError && error.status === 409 ? (
              <Button loading={pending} onClick={() => void refreshVersion()}>
                刷新并保留输入
              </Button>
            ) : undefined
          }
        />
      )}
      {tab !== "saved" && <div className="output-source-actions">
        <Button loading={pending} onClick={() => void inspect()}>
          预览字段
        </Button>
        {!draftRef && <>
          <Button type="primary" loading={pending} onClick={() => void save()}>
            保存产出配置
          </Button>
          {!["UNCONFIGURED", "DISABLED"].includes(config.status) && (
            <Popconfirm
              title="停用当前产出来源？"
              description="历史产出保留，后续任务不再使用此配置。"
              onConfirm={() => void disable()}
              disabled={pending || sourceLocked}
            >
              <Button danger disabled={pending || sourceLocked}>
                停用来源
              </Button>
            </Popconfirm>
          )}
        </>}
      </div>}
    </Form>
  );
}
