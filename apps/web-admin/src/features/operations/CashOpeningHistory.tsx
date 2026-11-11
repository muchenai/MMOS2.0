import { useCallback, useState } from "react";
import { Alert, Button, Modal, Pagination, Spin } from "antd";
import type { Schema } from "../projects/api";
import { financeTable } from "../../shared/finance/FinanceTable";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { cashBalanceApi } from "./cashBalanceApi";
import { useCashResource } from "./useCashResource";

const Table = financeTable("cash_balance");
export function CashOpeningHistory({ onClose }: { onClose: () => void }) {
  const [page, setPage] = useState(1);
  const state = useCashResource(useCallback(signal => cashBalanceApi.openingHistory((page - 1) * 20, signal), [page]), String(page));
  return <Modal title="期初变更记录" open centered width={900} onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>} styles={{ body: { maxHeight: "65vh", overflowY: "auto" } }}>
    {state.error && <Alert type="error" showIcon title={state.error.message} />}
    {!state.data && !state.error && <Spin />}
    {state.data && <><Table<Schema["CashOpeningHistoryItem"]> rowKey="id" pagination={false} dataSource={state.data.items} scroll={{ x: 850 }} columns={[
      { title: "版本", dataIndex: "version", width: 70 }, { title: "开账日期", dataIndex: "opening_date", width: 120 },
      { title: "期初余额（元）", dataIndex: "opening_amount", width: 160 }, { title: "更正原因", dataIndex: "reason" },
      { title: "核对依据", dataIndex: "evidence_reference" }, { title: "操作人", dataIndex: "actor_name", render: value => value || "未知" },
      { title: "操作时间", dataIndex: "created_at", render: formatDateTime, width: 170 },
    ]} /><Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} style={{ marginTop: 16 }} /></>}
  </Modal>;
}
