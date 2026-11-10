import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { canEditField, canReadField, permittedCashQuery, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useEffect, useMemo, useState } from "react";
import { Button, Select, Space, Typography } from "antd";
import { PageHeader } from "@mmos/ui";
import { CashFilters } from "./CashFilters";
import { initialCashQuery } from "./cashDates";
import { CashJournalEditor } from "./CashJournalEditor";
import { CashRecords } from "./CashRecords";
import type { CashEntriesQuery } from "./cashApi";
import { CashBalancePanel } from "./CashBalancePanel";
import "./cash.css";

export function CashJournalPage({ fieldAccess, canCreate = false, canAllocate = false, canViewBalance = false, navigate }: { fieldAccess?: FieldAccessMap; canCreate?: boolean; canAllocate?: boolean; canViewBalance?: boolean; navigate: (path: string) => void }) {
  const [inclusionState, setInclusionState] = useState<CashEntriesQuery["inclusion_state"]>(() => new URLSearchParams(window.location.search).get("state") === "PENDING_REVIEW" ? "PENDING_REVIEW" : undefined);
  const [query, setQuery] = useState(() => inclusionState ? { date_from: new URLSearchParams(window.location.search).get("from") || undefined } : initialCashQuery());
  const [create, setCreate] = useState<"income" | "expense">();
  useEffect(() => {
    const clear = () => { setCreate(undefined); setQuery({}); setInclusionState(undefined); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const listQuery = useMemo(() => permittedCashQuery({ date_from: query.date_from, date_to: query.date_to, payer: query.payer, inclusion_state: canReadField(fieldAccess, "inclusion_state") ? inclusionState : undefined }, fieldAccess), [query, fieldAccess, inclusionState]);
  return <section aria-label="现金日记账" className="cash-overview cash-journal-page">
    <PageHeader title="日记账" back={{ label: "返回工作台", onClick: () => navigate("/") }} />
    <CashBalancePanel onReviewHistory={date => { setQuery({ date_from: date }); setInclusionState("PENDING_REVIEW"); }} enabled={canViewBalance} dateFrom={listQuery.date_from} dateTo={listQuery.date_to} />
    <CashFilters canFilterDates={canReadField(fieldAccess, "business_date")} canFilterPayer={canReadField(fieldAccess, "payer")} value={query} onChange={setQuery} showGrain={false} />
    <section className="erp-table-region cash-journal-records" aria-label="日记账列表">
      <div className="cash-journal-toolbar" role="toolbar" aria-label="日记账操作">
        <Typography.Title level={5}>收支记录</Typography.Title>
        {canReadField(fieldAccess, "inclusion_state") && <Select id="cash-inclusion-filter" aria-label="筛选记账状态" allowClear placeholder="全部记账状态" value={inclusionState} onChange={setInclusionState} style={{ minWidth: 160 }} options={[{ value: "PENDING_REVIEW", label: "待核对" }, { value: "POSTED", label: "已记账" }, { value: "EXCLUDED", label: "不计入资金" }]} />}
        {canCreate && <Space wrap>
          {canEditField(fieldAccess, "income") && (canEditField(fieldAccess, "receivable_id") || canEditField(fieldAccess, "purpose") && canEditField(fieldAccess, "evidence_reference")) && <Button type="primary" onClick={() => setCreate("income")}>登记收入</Button>}
          {canEditField(fieldAccess, "expense") && (canEditField(fieldAccess, "finance_approval_id") || canEditField(fieldAccess, "purpose") && canEditField(fieldAccess, "evidence_reference")) && <Button type="primary" onClick={() => setCreate("expense")}>登记支出</Button>}
        </Space>}
      </div>
      <CashRecords query={listQuery} canManage={canAllocate} />
    </section>
    {create && <CashJournalEditor canAllocate={canAllocate} fieldAccess={fieldAccess} key={create} open direction={create} canManage={canCreate} onClose={() => setCreate(undefined)} onSaved={() => window.dispatchEvent(new Event("cash-journal:changed"))} onDenied={() => setCreate(undefined)} />}
  </section>;
}
