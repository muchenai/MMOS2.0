import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type Ref,
} from "react";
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
  Steps,
  Tag,
} from "antd";
import { FileUploadButton } from "../../shared/components/FileUploadButton";
import type { Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ApiError } from "../projects/api";
import { outputApi, sourceStatus, type OutputConfig } from "./api";
import { outputError, outputSourceError } from "./presentation";
import { OutputSourceMappingStep } from "./OutputSourceMappingStep";
import { OutputSourceConfirmStep } from "./OutputSourceConfirmStep";
import { computeOutputMappingMetrics } from "./outputMappingMetrics";
import "./output-source-form.css";

export type OutputSourceDraft = {
  getDraft: () => Promise<Schema["OutputConfigurationInput"] | null>;
  refreshVersion: () => Promise<void>;
};

export type OutputSourceInitialStep = "source" | "mapping";

const selectionPrompt = "请选择子表或视图";
type SourceChoice = { label: string; value: string };

function chosenSource(
  choices: SourceChoice[],
  source: string,
  manual?: string,
) {
  return (
    manual ??
    choices.find((choice) => choice.value === source)?.value ??
    (choices.length === 1 ? choices[0].value : undefined)
  );
}

function sourceFingerprint(
  values: {
    kind?: unknown;
    table_url?: unknown;
    file_id?: unknown;
    sheet_name?: unknown;
  },
  mapping: Record<string, string>,
  selected?: string,
) {
  const kind = values.kind === "FILE" ? "FILE" : "FEISHU";
  return JSON.stringify({
    kind,
    table_url:
      kind === "FEISHU" ? String(selected || values.table_url || "").trim() : "",
    file_id: kind === "FILE" ? Number(values.file_id) || null : null,
    sheet_name: kind === "FILE" ? String(values.sheet_name || "").trim() : "",
    mapping: Object.entries(mapping).sort(([left], [right]) =>
      left.localeCompare(right),
    ),
  });
}

export function OutputBasisNote({ config }: { config: OutputConfig }) {
  return (
    <Descriptions
      size="small"
      column={1}
      items={[
        {
          key: "quantity-basis",
          label: "产量统计口径",
          children: `${config.quantity_basis === "EFFECTIVE" ? "有效产量" : "产出量"}。人效按同一工作类型的有效产量合计 ÷ 出勤工时合计计算。`,
        },
      ]}
    />
  );
}

export function OutputSourceSummary({
  config,
  showBasis = true,
}: {
  config: OutputConfig;
  showBasis?: boolean;
}) {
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
                .join("；") || "使用系统标准列名",
          },
          {
            key: "missing",
            label: "缺失列",
            children: config.missing_columns?.join("、") || "—",
          },
        ]}
      />
      {config.schema_status === "FAILED" && (
        <Alert
          type="error"
          showIcon
          title="最近采集的字段校验失败，历史产出已保留"
          description={`${outputError(config.schema_error_code)}。如表头名称有调整，可点击「字段映射」或「修改产出表」重新预览并映射表头。`}
        />
      )}
      {Boolean(config.missing_columns?.length) && (
        <Alert
          type="warning"
          showIcon
          title="来源已保存，部分字段缺失"
          description="缺失字段保持为空，不计为 0。如因表头名称与系统标准列不一致导致缺失，可点击「字段映射」或在修改产出表时预览并手动映射表头。"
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
  initialStep = "source",
}: {
  config: OutputConfig;
  onSaved: () => void;
  onDenied: (error: Error) => void;
  onPendingChange?: (pending: boolean) => void;
  draftRef?: Ref<OutputSourceDraft>;
  onDirtyChange?: (dirty: boolean) => void;
  disabled?: boolean;
  savedConfig?: OutputConfig;
  initialStep?: OutputSourceInitialStep;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const kind = Form.useWatch("kind", form);
  const watchedValues = Form.useWatch([], { form, preserve: true });
  const wizard = Boolean(savedConfig);
  const [preview, setPreview] = useState<Schema["OutputMappingPreview"]>();
  const [step, setStep] = useState<0 | 1 | 2>(0);
  const [showSavedConfig, setShowSavedConfig] = useState(false);
  const [autoPreviewing, setAutoPreviewing] = useState(false);
  const previewPanel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (preview && !wizard) {
      previewPanel.current?.scrollIntoView?.({ block: "nearest" });
    }
  }, [preview, wizard]);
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
  const [{ options, manual }, setSourceChoices] = useState<{
    options: SourceChoice[];
    manual?: string;
  }>({ options: [] });
  const selected = chosenSource(
    options,
    String(watchedValues?.table_url || "").trim(),
    manual,
  );
  const dirty = Boolean(
    watchedValues &&
      sourceFingerprint(watchedValues, mapping, selected) !==
        sourceFingerprint(config, config.field_mapping || {}),
  );
  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);
  const [resolving, setResolving] = useState(false);
  useEffect(() => {
    onPendingChange?.(pending || resolving);
  }, [pending, resolving, onPendingChange]);
  const generation = useRef(0);
  const lock = useRef(false);
  const active = useRef(true);
  const autoPreviewRan = useRef(false);

  useEffect(() => {
    active.current = true;
    const clear = () => {
      active.current = false;
      generation.current += 1;
      form.resetFields();
      setSourceChoices({ options: [] });
      setPreview(undefined);
      setStep(0);
      setMapping({});
      setConfirmed(false);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => {
      active.current = false;
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    };
  }, [form]);

  const fail = useCallback(
    (cause: unknown) => {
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
    },
    [form, onDenied],
  );

  const upload = async (file: File) => {
    if (sourceLocked || lock.current || !config.can_edit || !active.current)
      return;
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
        setStep(0);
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
    sheet_name:
      values.kind === "FILE" ? String(values.sheet_name || "").trim() : "",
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
    const sheet = params.get("sheet"),
      table = params.get("table"),
      view = params.get("view");
    const matching = next.options.filter((option) => {
      if (option.resource_kind === "SHEETS") return option.table_id === sheet;
      return option.view_id === view && (!table || option.table_id === table);
    });
    const linked = matching.length === 1 ? matching[0] : undefined;
    const choices = next.options.map((option) => ({
      label: option.label,
      value: option === linked ? source : option.canonical_url,
    }));
    const kept = choices.some((choice) => choice.value === manual)
      ? manual
      : undefined;
    const selection = chosenSource(choices, source, kept);
    setSourceChoices({ options: choices, manual: kept });
    if (selected && selected !== selection) {
      setPreview(undefined);
      setStep(0);
      setMapping({});
      setConfirmed(false);
    }
    if (!choices.length) throw new Error("未找到可选择的子表或视图");
    return selection;
  };

  const resolveSelection = async (
    values: Record<string, string | number>,
    requestGeneration: number,
  ) => {
    checkSource(requestGeneration);
    if (values.kind !== "FEISHU") return undefined;
    if (selected) return selected;
    if (options.length) throw new Error(selectionPrompt);
    const source = String(values.table_url).trim();
    const params = new URL(source).searchParams;
    if (params.get("sheet") || (params.get("table") && params.get("view")))
      return source;
    const selection = await readSelection(source, requestGeneration);
    if (!selection) throw new Error(selectionPrompt);
    return selection;
  };

  const discover = async () => {
    if (
      sourceLocked ||
      resolving ||
      lock.current ||
      !active.current ||
      !config.can_edit
    )
      return;
    const requestGeneration = generation.current;
    lock.current = true;
    setResolving(true);
    setError(undefined);
    try {
      const values = await form.validateFields(["table_url"]);
      await readSelection(String(values.table_url).trim(), requestGeneration);
    } catch (cause) {
      if (
        generation.current === requestGeneration &&
        !(cause && typeof cause === "object" && "errorFields" in cause)
      )
        fail(cause);
    } finally {
      lock.current = false;
      if (active.current) setResolving(false);
    }
  };

  const inspect = async (opts?: { auto?: boolean }) => {
    if (
      sourceLocked ||
      resolving ||
      lock.current ||
      !active.current ||
      !config.can_edit
    )
      return;
    lock.current = true;
    setPending(true);
    if (opts?.auto) setAutoPreviewing(true);
    setError(undefined);
    const requestGeneration = generation.current;
    try {
      const values = await form.validateFields();
      const resolvedUrl = await resolveSelection(values, requestGeneration);
      checkSource(requestGeneration);
      if (values.kind === "FILE" && !values.file_id)
        throw new Error("请选择 CSV 或 XLSX 文件");
      const next = await outputApi.preview(
        config.project_id,
        payload(values, resolvedUrl),
      );
      if (active.current && generation.current === requestGeneration) {
        setPreview(next);
        setMapping((current) => {
          const retained = Object.fromEntries(
            Object.entries(current).filter(
              ([, sourceCol]) =>
                Boolean(sourceCol) && next.actual_columns.includes(sourceCol),
            ),
          );
          if (Object.keys(retained).length !== Object.keys(current).length) {
            setConfirmed(false);
          }
          return retained;
        });
        setFieldTab("unmatched");
        setShowColumnDetails(false);
        if (wizard) setStep(1);
      }
    } catch (cause) {
      if (
        generation.current === requestGeneration &&
        !(cause && typeof cause === "object" && "errorFields" in cause)
      )
        fail(cause);
    } finally {
      lock.current = false;
      if (active.current) {
        setPending(false);
        setAutoPreviewing(false);
      }
    }
  };

  const inspectRef = useRef(inspect);
  useEffect(() => {
    inspectRef.current = inspect;
  });

  useEffect(() => {
    if (!wizard || initialStep !== "mapping" || autoPreviewRan.current) return;
    if (!config.can_edit || sourceLocked) return;
    const hasConfiguredSource =
      config.kind === "FILE"
        ? Boolean(config.file_id)
        : Boolean(config.table_url?.trim());
    if (!hasConfiguredSource) return;
    autoPreviewRan.current = true;
    void inspectRef.current({ auto: true });
  }, [
    wizard,
    initialStep,
    config.can_edit,
    config.kind,
    config.file_id,
    config.table_url,
    sourceLocked,
  ]);

  const save = async () => {
    if (
      sourceLocked ||
      resolving ||
      lock.current ||
      !config.can_edit ||
      !active.current
    )
      return;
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
      if (
        generation.current === requestGeneration &&
        !(cause && typeof cause === "object" && "errorFields" in cause)
      )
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
    if (sourceLocked || lock.current || !active.current || !config.can_edit)
      return;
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
      if (
        !config.can_edit ||
        sourceFingerprint(form.getFieldsValue(), mapping, selected) ===
          sourceFingerprint(config, config.field_mapping || {})
      )
        return null;
      if (sourceLocked || !active.current || lock.current || resolving)
        throw new Error("请等待产出来源处理完成");
      const requestGeneration = generation.current;
      lock.current = true;
      try {
        const values = await form.validateFields();
        const resolvedUrl = await resolveSelection(values, requestGeneration);
        checkSource(requestGeneration);
        if (values.kind === "FILE" && !values.file_id)
          throw new Error("请选择 CSV 或 XLSX 文件");
        if (Object.keys(mapping).length && !confirmed)
          throw new Error("请确认使用以上字段映射");
        return payload(values, resolvedUrl);
      } catch (cause) {
        if (
          generation.current === requestGeneration &&
          !(cause && typeof cause === "object" && "errorFields" in cause)
        )
          fail(cause);
        throw cause;
      } finally {
        lock.current = false;
      }
    },
  }));

  if (!config.can_edit) return <OutputSourceSummary config={config} />;

  const activeStep: 0 | 1 | 2 = wizard ? (preview ? step : 0) : 0;
  const currentKind: "FEISHU" | "FILE" = kind === "FILE" ? "FILE" : "FEISHU";
  const selectedOptionLabel = options.find(
    (choice) => choice.value === selected,
  )?.label;
  const sourceLabel =
    currentKind === "FILE"
      ? filename || "已上传产出文件"
      : selectedOptionLabel
        ? `${selectedOptionLabel}（${selected || String(watchedValues?.table_url || "").trim()}）`
        : selected ||
          String(watchedValues?.table_url || config.table_url || "").trim();
  const hasCustomMapping = Object.keys(mapping).length > 0;
  const hasMissingRequired = Boolean(
    preview &&
      computeOutputMappingMetrics(preview, mapping, confirmed)
        .remainingMissingRequired.length > 0,
  );
  const savedMappingCount = Object.keys(savedConfig?.field_mapping || {}).length;
  const savedMissingCount = savedConfig?.missing_columns?.length || 0;
  const showError = Boolean(
    error &&
      !(error.message === selectionPrompt && options.length > 1 && !selected),
  );

  const handleStepClick = (next: number) => {
    if (pending || resolving || sourceLocked) return;
    if (next === 0) {
      setStep(0);
      setError(undefined);
    } else if ((next === 1 || next === 2) && preview) {
      setStep(next);
      setError(undefined);
    }
  };

  const sourceFields = (
    <>
      {wizard && autoPreviewing && (
        <Alert
          type="info"
          showIcon
          title="正在读取产出表表头，完成后自动进入字段映射步骤..."
          style={{ marginBottom: 12 }}
        />
      )}
      {wizard && savedConfig?.schema_status === "FAILED" && (
        <Alert
          type="error"
          showIcon
          title="最近采集的字段校验失败，历史产出已保留"
          description={`${outputError(savedConfig.schema_error_code)}。建议点击下方「下一步：预览字段」检查并重新映射表头。`}
          style={{ marginBottom: 12 }}
        />
      )}
      {wizard && savedMissingCount > 0 && (
        <Alert
          type="warning"
          showIcon
          title="来源已保存，部分字段缺失"
          description="缺失字段保持为空，不计为 0。如因表头名称与系统标准列名不一致，请点击「下一步：预览字段」手动映射表头。"
          style={{ marginBottom: 12 }}
        />
      )}
      {wizard && !savedMissingCount && savedConfig?.schema_status !== "FAILED" && (
        <Alert
          type="info"
          showIcon
          title="共 3 步：选择来源 → 预览与表头映射 → 确认并保存"
          description={
            hasCustomMapping
              ? `当前配置包含 ${Object.keys(mapping).length} 项自定义表头映射，请点击「下一步：预览字段」核对映射并在第 3 步确认后保存。`
              : "若产出表表头与系统标准字段名称不一致，点击「下一步：预览字段」后可采纳建议或手动指定列对应。"
          }
          style={{ marginBottom: 12 }}
        />
      )}
      <Form.Item name="kind" label="来源类型">
        <Select
          options={[
            { value: "FEISHU", label: "飞书表格" },
            { value: "FILE", label: "文件上传" },
          ]}
        />
      </Form.Item>
      {currentKind !== "FILE" ? (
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
            <Input
              autoFocus={initialStep !== "mapping"}
              placeholder="飞书电子表格、多维表格或 Wiki 链接"
            />
          </Form.Item>
          <Button
            loading={resolving}
            onClick={() => void discover()}
            style={{ marginBottom: 12 }}
          >
            读取子表或视图
          </Button>
          {options.length > 0 && (
            <Form.Item label="选择子表或视图">
              <Select
                aria-label="选择子表或视图"
                value={selected}
                placeholder={selectionPrompt}
                options={options}
                onChange={(value) => {
                  generation.current += 1;
                  setSourceChoices({ options, manual: value });
                  setPreview(undefined);
                  setStep(0);
                  setMapping({});
                  setConfirmed(false);
                  setError(undefined);
                }}
              />
            </Form.Item>
          )}
        </>
      ) : (
        <>
          <Form.Item name="file_id" hidden>
            <Input />
          </Form.Item>
          <label htmlFor={`output-file-${config.project_id}`}>产出文件</label>
          <div style={{ marginTop: 8, marginBottom: 12 }}>
            <FileUploadButton
              id={`output-file-${config.project_id}`}
              ariaLabel="上传产出文件"
              accept=".csv,.xlsx"
              disabled={pending || sourceLocked}
              fileName={filename}
              clearable={false}
              placeholder="支持 .csv、.xlsx 文件"
              onFileChange={(file, event) => {
                if (file) void upload(file);
                event.target.value = "";
              }}
            />
          </div>
          <Form.Item
            name="sheet_name"
            label="Excel 工作表名称"
            extra="多个工作表有数据时须指定名称；CSV 可留空。"
          >
            <Input />
          </Form.Item>
        </>
      )}
      <p className="ant-typography-secondary">
        保存仅更新来源；采集数据需发起同步。
      </p>
      <details style={{ marginBottom: 12 }}>
        <summary>读取规则</summary>
        <p>
          {currentKind === "FILE"
            ? "文件修改后须重新上传；多工作表须指定名称。"
            : "请核对所选子表或视图，保存后固定绑定。"}
        </p>
        <p>预览仅校验表头；同步读取完整数据，失败时保留历史记录。</p>
      </details>
    </>
  );

  const errorBanner = showError && error && (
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
      style={{ marginTop: 12 }}
    />
  );

  const disableButton = !["UNCONFIGURED", "DISABLED"].includes(
    config.status,
  ) && (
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
  );

  return (
    <Form
      form={form}
      className={
        wizard
          ? "output-source-form output-source-form--wizard"
          : "output-source-form"
      }
      layout="vertical"
      disabled={pending || sourceLocked}
      onValuesChange={() => {
        generation.current += 1;
        setError(undefined);
        setSourceChoices({ options: [] });
        setPreview(undefined);
        setStep(0);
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
      {wizard && savedConfig ? (
        <>
          <Steps
            size="small"
            className="output-source-wizard-steps"
            current={activeStep}
            status={showError ? "error" : undefined}
            onChange={handleStepClick}
            items={[
              {
                title: "选择产出来源",
                content: "填写链接或上传文件",
                disabled: pending || resolving || sourceLocked,
              },
              {
                title: "预览与表头映射",
                content: "核对并手动映射列名",
                disabled: !preview || pending || resolving || sourceLocked,
              },
              {
                title: "确认并保存",
                content: "确认映射并生效",
                disabled: !preview || pending || resolving || sourceLocked,
              },
            ]}
          />
          <div className="output-source-saved-bar">
            <div className="output-source-saved-bar-meta">
              <Tag
                color={
                  savedConfig.status === "CONFIGURED"
                    ? "success"
                    : savedConfig.status === "NEEDS_VALIDATION"
                      ? "warning"
                      : "default"
                }
              >
                {sourceStatus[savedConfig.status] || "未配置"}
              </Tag>
              <span>
                {savedMappingCount > 0
                  ? `已保存映射 ${savedMappingCount} 项`
                  : savedConfig.status === "CONFIGURED"
                    ? "当前使用系统标准列名"
                    : "尚未保存有效来源"}
              </span>
              {savedMissingCount > 0 && (
                <Tag color="warning">缺失 {savedMissingCount} 列</Tag>
              )}
            </div>
            <Button
              type="link"
              size="small"
              aria-expanded={showSavedConfig}
              disabled={false}
              onClick={() => setShowSavedConfig((current) => !current)}
            >
              {showSavedConfig ? "收起已保存配置" : "查看已保存配置"}
            </Button>
          </div>
          {showSavedConfig && (
            <div className="output-source-saved-panel">
              <OutputSourceSummary config={savedConfig} showBasis={false} />
            </div>
          )}
          <div className="output-source-step-body">
            <div hidden={activeStep !== 0}>{sourceFields}</div>
            {activeStep === 1 && preview && (
              <OutputSourceMappingStep
                preview={preview}
                sourceLabel={sourceLabel}
                mapping={mapping}
                confirmed={confirmed}
                disabled={pending || sourceLocked}
                fieldTab={fieldTab}
                onFieldTabChange={setFieldTab}
                showColumnDetails={showColumnDetails}
                onToggleColumnDetails={() =>
                  setShowColumnDetails((value) => !value)
                }
                onMappingChange={(updater) => {
                  setMapping(updater);
                  setConfirmed(false);
                }}
                onAdoptSuggested={(suggested) => {
                  setMapping((current) => ({ ...current, ...suggested }));
                  setConfirmed(false);
                }}
                wizardMode
              />
            )}
            {activeStep === 2 && preview && (
              <OutputSourceConfirmStep
                config={config}
                kind={currentKind}
                sourceLabel={sourceLabel}
                sheetName={String(watchedValues?.sheet_name || "").trim()}
                preview={preview}
                mapping={mapping}
                confirmed={confirmed}
                disabled={pending || sourceLocked}
                onConfirmedChange={(checked) => {
                  setConfirmed(checked);
                  if (checked) setError(undefined);
                }}
              />
            )}
          </div>
          {errorBanner}
          <div className="output-source-actions">
            {activeStep === 0 && (
              <>
                <Button
                  type="primary"
                  loading={pending}
                  disabled={pending || resolving || sourceLocked}
                  onClick={() => void inspect()}
                >
                  下一步：预览字段
                </Button>
                {!hasCustomMapping && (
                  <Button
                    loading={pending}
                    disabled={pending || resolving || sourceLocked}
                    onClick={() => void save()}
                  >
                    跳过预览直接保存
                  </Button>
                )}
                {disableButton}
              </>
            )}
            {activeStep === 1 && (
              <>
                <Button
                  disabled={pending || resolving || sourceLocked}
                  onClick={() => {
                    setStep(0);
                    setError(undefined);
                  }}
                >
                  上一步：修改来源
                </Button>
                <Button
                  loading={pending}
                  disabled={pending || resolving || sourceLocked}
                  onClick={() => void inspect()}
                >
                  重新预览
                </Button>
                <Button
                  type="primary"
                  disabled={pending || resolving || sourceLocked}
                  onClick={() => {
                    setStep(2);
                    setError(undefined);
                  }}
                >
                  下一步：确认配置
                </Button>
              </>
            )}
            {activeStep === 2 && (
              <>
                <Button
                  disabled={pending || resolving || sourceLocked}
                  onClick={() => {
                    setStep(1);
                    setError(undefined);
                  }}
                >
                  上一步：调整映射
                </Button>
                <Button
                  type="primary"
                  loading={pending}
                  disabled={
                    pending || resolving || sourceLocked || hasMissingRequired
                  }
                  onClick={() => void save()}
                >
                  保存产出配置
                </Button>
              </>
            )}
          </div>
        </>
      ) : (
        <>
          {sourceFields}
          {preview && (
            <OutputSourceMappingStep
              preview={preview}
              mapping={mapping}
              confirmed={confirmed}
              disabled={pending || sourceLocked}
              fieldTab={fieldTab}
              onFieldTabChange={setFieldTab}
              showColumnDetails={showColumnDetails}
              onToggleColumnDetails={() =>
                setShowColumnDetails((value) => !value)
              }
              onMappingChange={(updater) => {
                setMapping(updater);
                setConfirmed(false);
              }}
              onAdoptSuggested={(suggested) => {
                setMapping((current) => ({ ...current, ...suggested }));
                setConfirmed(false);
              }}
              previewRef={previewPanel}
            />
          )}
          {hasCustomMapping && (
            <Checkbox
              aria-label="确认使用以上字段映射"
              checked={confirmed}
              onChange={(event) => setConfirmed(event.target.checked)}
            >
              确认使用以上字段映射
            </Checkbox>
          )}
          {errorBanner}
          <div className="output-source-actions">
            <Button loading={pending} onClick={() => void inspect()}>
              预览字段
            </Button>
            {!draftRef && (
              <>
                <Button
                  type="primary"
                  loading={pending}
                  onClick={() => void save()}
                >
                  保存产出配置
                </Button>
                {disableButton}
              </>
            )}
          </div>
        </>
      )}
    </Form>
  );
}
