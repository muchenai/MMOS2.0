import { useMemo, useState } from "react";
import { Alert, Button, Space, Typography } from "antd";
import { CashFilters } from "./CashFilters";
import { initialCashQuery } from "./cashDates";
import { CashJournalEditor } from "./CashJournalEditor";
import { CashRecords } from "./CashRecords";
import "./cash.css";

export function CashJournalPage({ canManage, navigate }: { canManage: boolean; navigate: (path: string) => void }) {
  const [query, setQuery] = useState(initialCashQuery);
  const [create, setCreate] = useState(false);
  const listQuery = useMemo(() => ({ date_from: query.date_from, date_to: query.date_to, payer: query.payer }), [query]);
  return <section aria-label="现金日记账" className="cash-overview">
    <div className="cash-heading"><Typography.Title level={3}>现金日记账</Typography.Title><Space><Button onClick={() => navigate("/")}>返回工作台</Button>{canManage && <Button type="primary" onClick={() => setCreate(true)}>新增流水</Button>}</Space></div>
    <Alert type="info" showIcon title="独立登记真实现金收支" description="不自动导入旧项目回款。期初、零收支和作废记录保留在本台账，不计入概览有效交易。" />
    <CashFilters value={query} onChange={setQuery} showGrain={false} />
    <CashRecords query={listQuery} canManage={canManage} />
    {create && <CashJournalEditor open canManage={canManage} onClose={() => setCreate(false)} onSaved={() => window.dispatchEvent(new Event("cash-journal:changed"))} />}
  </section>;
}
