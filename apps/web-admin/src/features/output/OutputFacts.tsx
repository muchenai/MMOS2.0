import {
  Button,
  Checkbox,
  Descriptions,
  Modal,
  Popover,
  Space,
  Table,
  Tag,
  Tooltip,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { useContext, useState } from "react";
import type { OutputFact } from "./api";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { PilotNavigationContext } from "../../shared/navigation/pilotNavigation";
import { outputColumns, outputValue } from "./presentation";
import "../output-attendance/workspace.css";
const preferenceKey = "mmos.output.columns.v1";
const optionalColumns = [
  ...outputColumns.filter((key) => !["日期", "姓名", "工号"].includes(key)),
  "待确认量",
  "是否在项",
  "来源",
  "更新时间",
];
const defaults = [
  "人员类型",
  "项目标识",
  "项目名称",
  "项目角色",
  "工作类型",
  "子任务名称",
  "备注",
  "出勤工时",
  "产出量",
  "有效产出量",
  "待确认量",
  "项目结算工时",
  "确认状态",
  "是否在项",
  "来源",
  "更新时间",
];
function columnStorageKey(accountKey: string | null): string {
  return accountKey ? `${preferenceKey}.${accountKey}` : preferenceKey;
}
function initialColumns(accountKey: string | null) {
  try {
    const scopedKey = columnStorageKey(accountKey);
    const raw = localStorage.getItem(scopedKey) ?? (accountKey ? localStorage.getItem(preferenceKey) : null);
    const saved: unknown = JSON.parse(raw || "null");
    return Array.isArray(saved)
      ? saved.filter(
          (key): key is string =>
            typeof key === "string" && optionalColumns.includes(key),
        )
      : defaults;
  } catch {
    return defaults;
  }
}
export function OutputFacts({
  rows,
  count,
  page,
  onPage,
  currentSource,
  onPerson,
  projects,
}: {
  rows: OutputFact[];
  count: number;
  page: number;
  onPage: (page: number) => void;
  currentSource?: string;
  onPerson?: (person: string, source: string) => void;
  projects?: ReadonlyMap<number, { name: string; logical_source_id?: string | null }>;
}) {
  const accountKey = useContext(PilotNavigationContext)?.store.accountKey ?? null;
  const storageKey = columnStorageKey(accountKey);
  const [selected, setSelected] = useState<OutputFact>();
  const [visible, setVisible] = useState(() => initialColumns(accountKey));
  const setColumns = (next: string[]) => {
    setVisible(next);
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
    } catch {
      /* Column choices remain usable when browser storage is unavailable. */
    }
  };
  const setColumn = (key: string, checked: boolean) => {
    setColumns(checked ? [...visible, key] : visible.filter((item) => item !== key));
  };
  const field = (key: string, row: OutputFact) => {
    if (key === "有效产出量" && "effective_quantity" in row) return outputValue(row.effective_quantity);
    if (key === "人员类型") return outputValue(row.person_type);
    if (key === "工作类型") return outputValue(row.work_type);
    if (key === "确认状态")
      return <Tag>{outputValue(row.confirmation_status)}</Tag>;
    if (key === "来源") {
      const source = projects?.get(row.project_id)?.logical_source_id ?? currentSource;
      return (
        <Tag
          color={row.logical_source_id === source ? "blue" : "default"}
        >
          {row.logical_source_id === source ? "当前来源" : "历史来源"}
        </Tag>
      );
    }
    if (key === "更新时间") return formatDateTime(row.updated_at);
    if (key === "待确认量" || key === "是否在项") return "—";
    return outputValue(row.normalized_fields[key]);
  };
  const columns: ColumnsType<OutputFact> = [
    { title: "日期", dataIndex: "work_date", fixed: "left", width: 110 },
    {
      title: "姓名",
      fixed: "left",
      width: 120,
      render: (_, row) =>
        row.record_kind === "SUMMARY" ? (
          <Tag>项目汇总</Tag>
        ) : onPerson && row.can_view_person === true ? (
          <Button type="link" onClick={() => onPerson(row.person_key, row.logical_source_id)}>
            {row.person_name || row.employee_no}
          </Button>
        ) : (
          <Tooltip title={row.can_view_person === true ? undefined : row.person_view_reason || "无法定位人员"}>
            <span tabIndex={row.can_view_person === true ? undefined : 0}>{outputValue(row.person_name || row.employee_no)}</span>
          </Tooltip>
        ),
    },
    {
      title: "工号",
      dataIndex: "employee_no",
      fixed: "left",
      width: 110,
      render: outputValue,
    },
    ...(projects ? [{ title: "项目", width: 150, render: (_: unknown, row: OutputFact) => projects.get(row.project_id)?.name ?? "—" }] : []),
    ...optionalColumns
      .filter((key) => visible.includes(key))
      .map((key) => ({
        key,
        title: key,
        width: key === "更新时间" ? 180 : 130,
        render: (_: unknown, row: OutputFact) => field(key, row),
      })),
    {
      title: "操作",
      fixed: "right",
      width: 100,
      render: (_, row) => (
        <Button onClick={() => setSelected(row)}>全部字段</Button>
      ),
    },
  ];
  return (
    <>
      <div className="oa-detail-toolbar">
        <Popover
          title="选择显示列（仅保存到当前浏览器）"
          trigger="click"
          content={
            <Space
              orientation="vertical"
              style={{ maxHeight: 380, overflowY: "auto" }}
            >
              <span>日期、姓名、工号固定显示</span>
              <Button size="small" onClick={() => setColumns(defaults)}>
                恢复默认
              </Button>
              {optionalColumns.map((key) => (
                <Checkbox
                  key={key}
                  aria-label={`显示列：${key}`}
                  checked={visible.includes(key)}
                  onChange={(event) => setColumn(key, event.target.checked)}
                >
                  {key}
                </Checkbox>
              ))}
            </Space>
          }
        >
          <Button>列配置</Button>
        </Popover>
      </div>
      <Table
        sticky
        className="oa-scroll-table"
        rowKey="id"
        size="small"
        scroll={{ x: Math.max(1100, 440 + visible.length * 130) }}
        dataSource={rows}
        pagination={{
          current: page,
          pageSize: 20,
          total: count,
          showSizeChanger: false,
          onChange: onPage,
        }}
        columns={columns}
      />
      {selected && (
        <Modal
          title="产出记录 · 全部字段"
          open
          onCancel={() => setSelected(undefined)}
          footer={null}
          destroyOnHidden
          width={720}
          style={{ maxWidth: "calc(100vw - 32px)" }}
        >
          <Descriptions
            column={1}
            size="small"
            bordered
            items={[...outputColumns.map((key) => ({
              key,
              label: key,
              children: (
                <span style={{ overflowWrap: "anywhere" }}>
                  {key === "有效产出量" && "effective_quantity" in selected ? outputValue(selected.effective_quantity) : outputValue(selected.normalized_fields[key])}
                </span>
              ),
            })), ...("source_effective_quantity" in selected ? [{ key: "source-effective", label: "原始有效产出量", children: outputValue(selected.source_effective_quantity) }] : [])]}
          />
        </Modal>
      )}
    </>
  );
}
