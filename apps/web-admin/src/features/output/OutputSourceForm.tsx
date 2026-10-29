import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Form,
  Input,
  Popconfirm,
  Select,
  Space,
  Tag,
} from "antd";
import type { Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ApiError } from "../projects/api";
import { outputApi, sourceStatus, type OutputConfig } from "./api";
import { outputError } from "./presentation";
import "./output-source-form.css";
export type OutputSourceDraft = { getDraft: () => Promise<Schema["OutputConfigurationInput"] | null>; refreshVersion: () => Promise<void> };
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
export function OutputSourceSummary({ config }: { config: OutputConfig }) {
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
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
      <div>每次采集读取最新表头；上方列名记录保存来源时的校验结果。</div>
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
  disabled = false,
}: {
  config: OutputConfig;
  onSaved: () => void;
  onDenied: (error: Error) => void;
  onPendingChange?: (pending: boolean) => void;
  draftRef?: Ref<OutputSourceDraft>;
  onDirtyChange?: (dirty: boolean) => void;
  disabled?: boolean;
}) {
  const [form] = Form.useForm();
  const kind = Form.useWatch("kind", form);
  const watchedValues = Form.useWatch([], form);
  const [preview, setPreview] = useState<Schema["OutputMappingPreview"]>();
  const [mapping, setMapping] = useState<Record<string, string>>(
    config.field_mapping || {},
  );
  const [version, setVersion] = useState(config.version);
  const [confirmed, setConfirmed] = useState(false);
  const [pending, setPending] = useState(false);
  const [showMatched, setShowMatched] = useState(false);
  const [showColumnDetails, setShowColumnDetails] = useState(false);
  const [error, setError] = useState<Error>();
  const [filename, setFilename] = useState(config.file_name);
  const [options, setOptions] = useState<Schema["OutputSourceOption"][]>([]);
  const [selected, setSelected] = useState<string>();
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
    if (lock.current || !config.can_edit || !active.current) return;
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
  ): Schema["OutputConfigurationInput"] => ({
    version,
    kind: values.kind === "FILE" ? "FILE" : "FEISHU",
    mapping_confirmed: confirmed,
    table_url: values.kind === "FEISHU" ? String(selected || values.table_url || "").trim() : "",
    file_id: values.kind === "FILE" ? Number(values.file_id) || null : null,
    sheet_name: values.kind === "FILE" ? String(values.sheet_name || "").trim() : "",
    ...(Object.keys(mapping).length
      ? { field_mapping: mapping, mapping_confirmed: confirmed }
      : {}),
  });
  const requireSelection = (values: Record<string, string | number>) => {
    if (values.kind !== "FEISHU") return;
    const url = new URL(selected || String(values.table_url));
    if (url.pathname.includes("/sheets/") && !url.searchParams.get("sheet"))
      throw new Error("电子表格链接必须包含 sheet 参数");
    if (url.pathname.includes("/base/") && !url.searchParams.get("view"))
      throw new Error("多维表格链接必须包含 view 参数");
  };
  const discover = async () => {
    if (resolving || lock.current || !active.current || !config.can_edit) return;
    const requestGeneration = generation.current;
    setResolving(true);
    setError(undefined);
    try {
      const values = await form.validateFields(["table_url"]);
      const next = await outputApi.sourceOptions(config.project_id, String(values.table_url));
      if (active.current && generation.current === requestGeneration) {
        setOptions(next.options);
        setSelected(undefined);
        if (!next.options.length) setError(new Error("未找到可选择的子表或视图"));
      }
    } catch (cause) {
      if (generation.current === requestGeneration && !(cause && typeof cause === "object" && "errorFields" in cause)) fail(cause);
    } finally {
      if (active.current) setResolving(false);
    }
  };
  const inspect = async () => {
    if (lock.current || !active.current || !config.can_edit) return;
    lock.current = true;
    setPending(true);
    setError(undefined);
    const requestGeneration = generation.current;
    try {
      const values = await form.validateFields();
      requireSelection(values);
      if (values.kind === "FILE" && !values.file_id)
        throw new Error("请选择 CSV 或 XLSX 文件");
      const next = await outputApi.preview(config.project_id, payload(values));
      if (active.current && generation.current === requestGeneration) setPreview(next);
    } catch (cause) {
      if (!(cause && typeof cause === "object" && "errorFields" in cause))
        fail(cause);
    } finally {
      lock.current = false;
      if (active.current) setPending(false);
    }
  };
  const save = async () => {
    if (lock.current || !config.can_edit || !active.current) return;
    lock.current = true;
    setPending(true);
    setError(undefined);
    try {
      const values = await form.validateFields();
      requireSelection(values);
      if (values.kind === "FILE" && !values.file_id)
        throw new Error("请选择 CSV 或 XLSX 文件");
      if (Object.keys(mapping).length && !confirmed)
        throw new Error("请确认使用以上字段映射");
      await outputApi.save(config.project_id, payload(values));
      if (active.current) onSaved();
    } catch (cause) {
      if (!(cause && typeof cause === "object" && "errorFields" in cause))
        fail(cause);
    } finally {
      lock.current = false;
      if (active.current) setPending(false);
    }
  };
  const refreshVersion = async (propagate = false) => {
    if (lock.current || !active.current) return;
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
    if (lock.current || !active.current || !config.can_edit) return;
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
      if (!active.current || lock.current || resolving) throw new Error("请等待产出来源处理完成");
      try {
        const values = await form.validateFields();
        requireSelection(values);
        if (values.kind === "FILE" && !values.file_id) throw new Error("请选择 CSV 或 XLSX 文件");
        if (Object.keys(mapping).length && !confirmed) throw new Error("请确认使用以上字段映射");
        return payload(values);
      } catch (cause) {
        if (!(cause && typeof cause === "object" && "errorFields" in cause)) fail(cause);
        throw cause;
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
  const pendingColumns = preview?.canonical_columns.filter(target => !normalColumns.includes(target) && (mapping[target] || preview.suggested_mapping[target])) || [];
  if (!config.can_edit) return <OutputSourceSummary config={config} />;
  return (
    <Form
      form={form}
      className="output-source-form"
      layout="vertical"
      disabled={pending || disabled}
      onValuesChange={() => {
        generation.current += 1;
        setOptions([]);
        setSelected(undefined);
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
          <Select aria-label="选择子表或视图" value={selected} placeholder="请明确选择，不会自动选择第一项"
            options={options.map(option => ({ label: option.label, value: option.canonical_url }))}
            onChange={value => { generation.current += 1; setSelected(value); setPreview(undefined); setMapping({}); setConfirmed(false); setError(undefined); }} />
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
            disabled={pending || disabled}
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
            extra="包含多个有数据的工作表时，必须指定名称；CSV 可留空。"
          >
            <Input />
          </Form.Item>
        </>
      )}
      <Alert
        type="info"
        title={
          kind === "FILE"
            ? "文件是本次上传快照；本地文件修改后需重新上传。保存只更新绑定，不立即同步。"
            : "可粘贴文档链接并读取子表或视图，明确选择后保存。保存会同步更新项目启动资料，后续每次采集都会读取最新字段，不立即同步数据。"
        }
        style={{ marginBottom: 12 }}
      />
      <Button loading={pending} onClick={() => void inspect()}>
        预览字段
      </Button>
      {preview && (
        <div className="output-source-preview">
          <Alert showIcon type="info"
            title={preview.read_mode === "CALCULATED" ? "公式引用表 · 读取当前子表计算结果" : "字段预览"}
            description={preview.read_mode === "CALCULATED"
              ? "字段预览不代表全表校验通过；同步会重新读取并核对完整结果，失败时保留历史记录，不自动删除缺失记录。"
              : "字段预览仅检查表头，不代表全表校验通过；同步会重新读取全表，后续行中的引用公式可能触发计算结果读取。"}
            style={{ marginBottom: 12 }} />
          <div className="output-source-preview-summary">
            <div className="output-source-preview-counts"><Tag color="success">已匹配 {normalColumns.length}</Tag><Tag color="processing">待确认 {pendingColumns.length}</Tag><Tag color="warning">缺失 {preview.canonical_columns.length - normalColumns.length - pendingColumns.length}</Tag><Tag>未使用 {skippedColumns.length}</Tag></div>
            <Button type="link" onClick={() => setShowColumnDetails(value => !value)}>{showColumnDetails ? "收起列名详情" : "查看列名详情"}</Button>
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
          {Object.keys(suggestedMapping).length > 0 && (
            <Alert
              type="info"
              showIcon
              title="发现可对应的字段名称"
              description="请核对以下建议。采用后仍需确认并保存；未选择的列将跳过，不会自动识别或计为 0。"
              action={
                <Button
                  disabled={pending || disabled}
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
          <div className="output-source-mapping-scroll">
          <table className="output-source-mapping" aria-label="字段预览与映射">
            <thead><tr><th>系统字段</th><th>来源列</th><th>状态</th></tr></thead>
            <tbody>{[...preview.canonical_columns.filter(target => !normalColumns.includes(target)), ...(showMatched ? normalColumns : [])].map((target) => (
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
                <Select
                  aria-label={`字段映射：${target}`}
                  allowClear
                  disabled={disabled || pending || preview.actual_columns.includes(target)}
                  value={mapping[target]}
                  placeholder={
                    preview.actual_columns.includes(target)
                      ? `使用原名列：${target}`
                      : "不映射，保留缺失值"
                  }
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
                />
                </td>
                <td><Tag color={normalColumns.includes(target) ? "success" : pendingColumns.includes(target) ? "processing" : "warning"}>{normalColumns.includes(target) ? "已匹配" : pendingColumns.includes(target) ? "待确认映射" : "缺失"}</Tag></td>
              </tr>
            ))}</tbody>
          </table>
          </div>
          {normalColumns.length > 0 && <Button type="link" onClick={() => setShowMatched(value => !value)}>{showMatched ? "收起" : "展开"}已匹配字段（{normalColumns.length}）</Button>}
        </div>
      )}
      {Object.keys(mapping).length > 0 && (
        <Checkbox
          aria-label="确认使用以上字段映射"
          checked={confirmed}
          onChange={(event) => setConfirmed(event.target.checked)}
        >
          确认使用以上字段映射
        </Checkbox>
      )}
      {error && (
        <Alert
          type="error"
          showIcon
          title={error.message}
          action={
            error instanceof ApiError && error.status === 409 ? (
              <Button loading={pending} onClick={() => void refreshVersion()}>
                刷新版本并保留输入
              </Button>
            ) : undefined
          }
        />
      )}
      {!draftRef && <Space style={{ marginTop: 16 }}>
        <Button type="primary" loading={pending} onClick={() => void save()}>
          保存产出配置
        </Button>
        {!["UNCONFIGURED", "DISABLED"].includes(config.status) && (
          <Popconfirm
            title="停用当前产出来源？"
            description="历史产出保留，后续任务不再使用此配置。"
            onConfirm={() => void disable()}
            disabled={pending}
          >
            <Button danger disabled={pending}>
              停用来源
            </Button>
          </Popconfirm>
        )}
      </Space>}
    </Form>
  );
}
