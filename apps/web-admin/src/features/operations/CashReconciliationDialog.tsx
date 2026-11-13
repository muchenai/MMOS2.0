import { useCallback, useState } from "react";
import { Alert, Button, Modal, Pagination, Spin, Tag } from "antd";
import { canReadField } from "../../shared/finance/fieldAccess";
import { financeTable } from "../../shared/finance/FinanceTable";
import { formatDateTime } from "../../shared/presentation/dateTime";
import type { Schema } from "../projects/api";
import { cashAdjustmentsApi } from "./cashAdjustmentsApi";
import { useCashResource } from "./useCashResource";

const Table = financeTable("cash_balance");
export function CashReconciliationDialog({ onClose }: { onClose: () => void }) {
  return <Modal title="旧总账核对记录" open width={1000} onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>}><ReconciliationHistory /></Modal>;
}

function ReconciliationHistory() {
  const [page, setPage] = useState(1);
  const state = useCashResource(useCallback(signal => cashAdjustmentsApi.reconciliations((page - 1) * 20, signal), [page]), `${page}`);
  if (!state.data) return state.error ? <Alert type="error" title={state.error.message} /> : <Spin />;
  return <><Table<Schema["CashReconciliationOut"]> rowKey="id" pagination={false} dataSource={state.data.items} scroll={{ x: 1100 }} columns={[
    { title: "核对日期", dataIndex: "as_of_date", width: 120 }, { title: "实际余额（元）", dataIndex: "actual_balance" },
    { title: "当时系统余额（元）", dataIndex: "system_balance" }, { title: "差额（元）", dataIndex: "difference" },
    { title: "核对状态", render: (_: unknown, row) => row.is_stale ? <Tag color="warning">资金已变化，需重核</Tag> : canReadField(row.field_access, "difference") ? <Tag color={row.difference === "0.00" ? "success" : "error"}>{row.difference === "0.00" ? "一致" : "有差异"}</Tag> : "无权限" },
    { title: "核对说明", dataIndex: "reason" }, { title: "依据", dataIndex: "evidence_reference" }, { title: "操作人", dataIndex: "actor_name", render: (value: string | null) => value ?? "—" }, { title: "记录时间", dataIndex: "created_at", render: formatDateTime, width: 170 },
  ]} /><Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} style={{ marginTop: 16 }} /></>;
}
