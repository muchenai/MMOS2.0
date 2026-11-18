import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { canEditField, canReadField, permittedCashQuery, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button, Select, Space, Typography } from "antd";
import { PageHeader, useStickyStack } from "@mmos/ui";
import { CashFilters } from "./CashFilters";
import { initialCashQuery } from "./cashDates";
import { CashJournalEditor } from "./CashJournalEditor";
import { CashRecords } from "./CashRecords";
import type { CashEntriesQuery } from "./cashApi";
import type { CashQuery } from './cashApi';
import "./cash.css";

const journalStickyLayers = [":scope > .cash-journal-records > .cash-filters:has(> *)"];

export function CashJournalPage({ fieldAccess, canCreate = false, canAllocate = false, navigate }: { fieldAccess?: FieldAccessMap; canCreate?: boolean; canAllocate?: boolean; navigate: (path: string) => void }) {
  const root = useRef<HTMLElement>(null);
  useStickyStack(root, journalStickyLayers);
  const [inclusionState, setInclusionState] = useState<CashEntriesQuery["inclusion_state"]>(() => new URLSearchParams(window.location.search).get("state") === "PENDING_REVIEW" ? "PENDING_REVIEW" : undefined);
  const [query, setQuery] = useState<CashQuery>(() => { const params = new URLSearchParams(window.location.search); const id = params.get('bank_account_id'); return { ...(inclusionState ? {} : initialCashQuery()), ...(params.get('from') ? { date_from: params.get('from')! } : {}), ...(params.get('to') ? { date_to: params.get('to')! } : {}), bank_account_id: id && /^[1-9]\d*$/.test(id) ? Number(id) : undefined }; });
  const [create, setCreate] = useState<"income" | "expense">();
  useEffect(() => {
    const clear = () => { setCreate(undefined); setQuery({}); setInclusionState(undefined); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const listQuery = useMemo(() => permittedCashQuery({ bank_account_id: fieldAccess?.bank_account_id?.read === "full" ? query.bank_account_id : undefined, date_from: query.date_from, date_to: query.date_to, payer: query.payer, inclusion_state: canReadField(fieldAccess, "inclusion_state") ? inclusionState : undefined }, fieldAccess), [query, fieldAccess, inclusionState]);
  return <section ref={root} aria-label="现金日记账" className="cash-overview cash-journal-page">
    <PageHeader title="日记账" back={{ label: "返回工作台", onClick: () => navigate("/") }} />
    <section className="erp-table-region cash-journal-records" aria-label="日记账列表">
      <div className="cash-journal-toolbar" role="toolbar" aria-label="日记账操作">
        <Typography.Title level={5}>收支记录</Typography.Title>
        {canCreate && <Space wrap>
          {canEditField(fieldAccess, "income") && (canEditField(fieldAccess, "receivable_id") || canEditField(fieldAccess, "purpose") && canEditField(fieldAccess, "evidence_reference")) && <Button type="primary" onClick={() => setCreate("income")}>登记收入</Button>}
          {canEditField(fieldAccess, "expense") && (canEditField(fieldAccess, "finance_approval_id") || canEditField(fieldAccess, "purpose") && canEditField(fieldAccess, "evidence_reference")) && <Button type="primary" onClick={() => setCreate("expense")}>登记支出</Button>}
        </Space>}
      </div>
      <CashFilters showBank={fieldAccess?.bank_account_id?.read === "full"} canFilterDates={canReadField(fieldAccess, "business_date")} canFilterPayer={canReadField(fieldAccess, "payer")} value={query} onChange={setQuery} showGrain={false}
        actions={canReadField(fieldAccess, "inclusion_state") && <Select id="cash-inclusion-filter" aria-label="筛选记账状态" allowClear placeholder="全部记账状态" value={inclusionState} onChange={setInclusionState} className="cash-journal-inclusion" options={[{ value: "PENDING_REVIEW", label: "待核对" }, { value: "POSTED", label: "已记账" }, { value: "EXCLUDED", label: "不计入资金" }]} />}
      />
      <CashRecords sticky query={listQuery} canManage={canAllocate} />
    </section>
    {create && <CashJournalEditor canAllocate={canAllocate} fieldAccess={fieldAccess} key={create} open direction={create} canManage={canCreate} onClose={() => setCreate(undefined)} onSaved={() => window.dispatchEvent(new Event("cash-journal:changed"))} onDenied={() => setCreate(undefined)} />}
  </section>;
}
