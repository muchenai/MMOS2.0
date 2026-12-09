import type { RefObject } from "react";
import { Alert, Button, Select, Tabs, Tag } from "antd";
import type { Schema } from "../projects/api";
import { computeOutputMappingMetrics } from "./outputMappingMetrics";

export function OutputSourceMappingStep({
  preview,
  sourceLabel,
  mapping,
  confirmed,
  disabled,
  fieldTab,
  onFieldTabChange,
  showColumnDetails,
  onToggleColumnDetails,
  onMappingChange,
  onAdoptSuggested,
  previewRef,
  wizardMode = false,
}: {
  preview: Schema["OutputMappingPreview"];
  sourceLabel?: string;
  mapping: Record<string, string>;
  confirmed: boolean;
  disabled: boolean;
  fieldTab: string;
  onFieldTabChange: (tab: string) => void;
  showColumnDetails: boolean;
  onToggleColumnDetails: () => void;
  onMappingChange: (
    updater: (current: Record<string, string>) => Record<string, string>,
  ) => void;
  onAdoptSuggested: (suggested: Record<string, string>) => void;
  previewRef?: RefObject<HTMLDivElement | null>;
  wizardMode?: boolean;
}) {
  const {
    matchedColumns,
    skippedColumns,
    suggestedMapping,
    normalColumns,
    unmatchedColumns,
    pendingColumns,
    missingColumns,
    remainingMissingRequired,
    customMappingEntries,
  } = computeOutputMappingMetrics(preview, mapping, confirmed);

  let activeFieldTab = fieldTab;
  if (!unmatchedColumns.length) activeFieldTab = "matched";
  else if (!normalColumns.length) activeFieldTab = "unmatched";

  const suggestedEntries = Object.entries(suggestedMapping);
  const allStandardMatched =
    unmatchedColumns.length === 0 && customMappingEntries.length === 0;

  return (
    <div ref={previewRef} className="output-source-preview" aria-live="polite">
      {wizardMode && sourceLabel && (
        <div className="output-source-step-context">
          <span className="output-source-step-context-label">当前来源</span>
          <span className="output-source-step-context-value">{sourceLabel}</span>
        </div>
      )}
      <Alert
        showIcon
        type={allStandardMatched && wizardMode ? "success" : "info"}
        title={
          preview.read_mode === "CALCULATED"
            ? "公式引用表 · 读取当前子表计算结果"
            : allStandardMatched && wizardMode
              ? `全部 ${normalColumns.length} 个系统字段均已按标准列名匹配`
              : "字段预览与表头映射"
        }
        description={
          preview.read_mode === "CALCULATED"
            ? "同步时校验完整计算结果，读取失败保留历史记录。"
            : allStandardMatched && wizardMode
              ? "无需手动映射表头，可直接点击下方「下一步：确认配置」完成保存。"
              : "预览仅校验表头，同步时校验完整数据。若表头与系统标准列名不一致，可在下方手动选择对应来源列。"
        }
        style={{ marginBottom: 12 }}
      />
      <div className="output-source-preview-summary">
        <div className="output-source-preview-counts">
          <Tag color="success">已匹配 {normalColumns.length}</Tag>
          <Tag color="processing">待确认 {pendingColumns.length}</Tag>
          <Tag color="warning">
            缺失 {unmatchedColumns.length - pendingColumns.length}
          </Tag>
          {remainingMissingRequired.length > 0 && (
            <Tag color="error">必填缺失 {remainingMissingRequired.length}</Tag>
          )}
          <Tag>未使用 {skippedColumns.length}</Tag>
        </div>
        <Button
          type="link"
          aria-expanded={showColumnDetails}
          onClick={onToggleColumnDetails}
        >
          {showColumnDetails ? "收起列名详情" : "查看列名详情"}
        </Button>
        {showColumnDetails && (
          <div className="output-source-column-details">
            <p>实际列：{preview.actual_columns.join("、") || "—"}</p>
            <p>已匹配列：{matchedColumns.join("、") || "—"}</p>
            <p>跳过列：{skippedColumns.join("、") || "—"}</p>
            <p>
              缺失列：{missingColumns.join("、") || "—"}；缺失字段保持为空。
            </p>
          </div>
        )}
      </div>
      {remainingMissingRequired.length > 0 && (
        <Alert
          type="warning"
          showIcon
          title="缺少必填字段"
          description={`${remainingMissingRequired.join("、")}。如源表使用其他表头名称，可在下方选择对应列完成映射。`}
          style={{ marginBottom: 12 }}
        />
      )}
      {suggestedEntries.length > 0 && (
        <Alert
          type="info"
          showIcon
          title={`发现 ${suggestedEntries.length} 个可对应的字段名称`}
          description={`${suggestedEntries
            .map(([target, source]) => `${target} ← ${source}`)
            .join("；")}。未映射字段为空，不计为零。`}
          action={
            <Button
              type="primary"
              size="small"
              disabled={disabled}
              onClick={() => onAdoptSuggested(suggestedMapping)}
            >
              采用建议映射
            </Button>
          }
          style={{ marginBottom: 12 }}
        />
      )}
      {wizardMode && customMappingEntries.length > 0 && (
        <p className="output-source-mapping-hint">
          已选择 {customMappingEntries.length}{" "}
          项自定义表头映射，将在下一步（第 3 步）集中核对并勾选确认后生效。
        </p>
      )}
      <Tabs
        size="small"
        type="card"
        aria-label="字段匹配状态"
        activeKey={activeFieldTab}
        onChange={onFieldTabChange}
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
              <table
                className="output-source-mapping"
                aria-label="字段预览与映射"
              >
                <thead>
                  <tr>
                    <th>系统字段</th>
                    <th>来源列</th>
                    <th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {columns.map((target) => (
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
                        {preview.actual_columns.includes(target) ? (
                          mapping[target] || target
                        ) : (
                          <Select
                            aria-label={`字段映射：${target}`}
                            allowClear
                            disabled={disabled}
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
                                    ([k, v]) => k !== target && v === column,
                                  ),
                              }))}
                            onChange={(value) => {
                              onMappingChange((current) => {
                                const next = { ...current };
                                if (value) next[target] = value;
                                else delete next[target];
                                return next;
                              });
                            }}
                          />
                        )}
                      </td>
                      <td>
                        <Tag
                          color={
                            normalColumns.includes(target)
                              ? "success"
                              : pendingColumns.includes(target)
                                ? "processing"
                                : "warning"
                          }
                        >
                          {normalColumns.includes(target)
                            ? "已匹配"
                            : pendingColumns.includes(target)
                              ? "待确认映射"
                              : "缺失"}
                        </Tag>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ),
        }))}
      />
    </div>
  );
}
