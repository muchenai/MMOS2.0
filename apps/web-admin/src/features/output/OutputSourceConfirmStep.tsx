import { Alert, Checkbox, Descriptions, Space, Tag } from "antd";
import type { Schema } from "../projects/api";
import type { OutputConfig } from "./api";
import { computeOutputMappingMetrics } from "./outputMappingMetrics";

export function OutputSourceConfirmStep({
  config,
  kind,
  sourceLabel,
  sheetName,
  preview,
  mapping,
  confirmed,
  disabled,
  onConfirmedChange,
}: {
  config: OutputConfig;
  kind: "FEISHU" | "FILE";
  sourceLabel: string;
  sheetName?: string;
  preview: Schema["OutputMappingPreview"];
  mapping: Record<string, string>;
  confirmed: boolean;
  disabled: boolean;
  onConfirmedChange: (checked: boolean) => void;
}) {
  const {
    matchedColumns,
    skippedColumns,
    missingColumns,
    remainingMissingRequired,
    customMappingEntries,
  } = computeOutputMappingMetrics(preview, mapping, confirmed);
  const standardMatchedCount = matchedColumns.length - customMappingEntries.length;

  return (
    <Space orientation="vertical" size="middle" className="output-source-confirm-step">
      <Descriptions
        size="small"
        bordered
        column={1}
        items={[
          {
            key: "kind",
            label: "来源类型",
            children: kind === "FILE" ? "文件上传" : "飞书表格",
          },
          {
            key: "source",
            label: kind === "FILE" ? "产出文件" : "飞书来源",
            children: (
              <span style={{ overflowWrap: "anywhere" }}>
                {sourceLabel || "—"}
                {kind === "FILE" && sheetName ? `（工作表：${sheetName}）` : ""}
              </span>
            ),
          },
          {
            key: "basis",
            label: "产量统计口径",
            children: config.quantity_basis === "EFFECTIVE" ? "有效产量" : "产出量",
          },
          {
            key: "summary",
            label: "字段核对概览",
            children: (
              <div className="output-source-preview-counts">
                <Tag color="success">标准匹配 {Math.max(0, standardMatchedCount)}</Tag>
                <Tag color={customMappingEntries.length > 0 ? "processing" : "default"}>
                  手动映射 {customMappingEntries.length}
                </Tag>
                <Tag color={missingColumns.length > 0 ? "warning" : "default"}>
                  缺失 {missingColumns.length}
                </Tag>
                <Tag>未使用 {skippedColumns.length}</Tag>
              </div>
            ),
          },
        ]}
      />

      {customMappingEntries.length > 0 ? (
        <div className="output-source-confirm-box">
          <div className="output-source-confirm-box-header">
            <strong>手动表头映射清单（共 {customMappingEntries.length} 项）</strong>
            <Tag color={confirmed ? "success" : "processing"}>
              {confirmed ? "已确认" : "待确认"}
            </Tag>
          </div>
          <table className="output-source-mapping" aria-label="待确认字段映射清单">
            <thead>
              <tr>
                <th>系统字段</th>
                <th>来源实际列</th>
              </tr>
            </thead>
            <tbody>
              {customMappingEntries.map(([target, actual]) => (
                <tr key={target}>
                  <th scope="row">{target}</th>
                  <td>{actual}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="output-source-confirm-check">
            <Checkbox
              aria-label="确认使用以上字段映射"
              checked={confirmed}
              disabled={disabled}
              onChange={(event) => onConfirmedChange(event.target.checked)}
            >
              确认使用以上字段映射
            </Checkbox>
            {!confirmed && (
              <span className="output-source-confirm-note">
                请核对上方对应关系并勾选确认后再保存配置。
              </span>
            )}
          </div>
        </div>
      ) : remainingMissingRequired.length === 0 ? (
        <Alert
          type="success"
          showIcon
          title="已匹配字段均使用系统标准列名，无需手动确认表头映射"
          description="核对上方来源信息无误后，点击「保存产出配置」即可生效；采集数据需在保存后发起同步。"
        />
      ) : null}

      {remainingMissingRequired.length > 0 && (
        <Alert
          type="warning"
          showIcon
          title="仍有必填字段未匹配"
          description={`${remainingMissingRequired.join("、")}。请点击「上一步：调整映射」补充列映射，或返回第 1 步重新上传/更换产出来源后再保存。`}
        />
      )}

      {remainingMissingRequired.length === 0 && missingColumns.length > 0 && (
        <Alert
          type="info"
          showIcon
          title={`以下 ${missingColumns.length} 个可选字段缺失`}
          description={`${missingColumns.join("、")}。缺失字段保持为空，不计为 0，保存后仍可随时调整映射。`}
        />
      )}
    </Space>
  );
}
