import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { canEditField, canReadField, permittedCashQuery, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useEffect, useMemo, useState } from "react";
import { Button, Select } from "antd";
import { SlottedScrollList } from "../../shared/finance/scrollListSlots";
import { BankImportWizard } from "../banking/BankImports";
import { CashFilters } from "./CashFilters";
import { initialCashQuery } from "./cashDates";
import { CashJournalEditor } from "./CashJournalEditor";
import { CashRecords } from "./CashRecords";
import type { CashEntriesQuery } from "./cashApi";
import type { CashQuery } from './cashApi';
import "./cash.css";

type JournalAction = "income" | "expense" | "import";
type CashJournalProps = {
  fieldAccess?: FieldAccessMap; canCreate?: boolean; canAllocate?: boolean;
  canImport?: boolean; canViewBankAccounts?: boolean;
};
const UNALLOCATED_FIELDS = ["income", "expense", "allocation_amount", "unallocated_amount", "status", "inclusion_state", "is_opening"] as const;
const refreshJournal = () => window.dispatchEvent(new Event("cash-journal:changed"));
type UnallocatedDirection = "income" | "expense";

export function CashJournalPage({ fieldAccess, canCreate = false, canAllocate = false, canImport = false, canViewBankAccounts = false }: CashJournalProps) {
  const [inclusionState, setInclusionState] = useState<CashEntriesQuery["inclusion_state"]>(() => new URLSearchParams(window.location.search).get("state") === "PENDING_REVIEW" ? "PENDING_REVIEW" : undefined);
  const [unallocatedDirection, setUnallocatedDirection] = useState<UnallocatedDirection | undefined>(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("unallocated_only") !== "1" && params.get("unallocated_only") !== "true") return undefined;
    const direction = params.get("direction");
    return direction === "income" || direction === "expense" ? direction : undefined;
  });
  const [query, setQuery] = useState<CashQuery>(() => { const params = new URLSearchParams(window.location.search); const id = params.get('bank_account_id'); return { ...(inclusionState || unallocatedDirection ? {} : initialCashQuery()), ...(params.get('from') ? { date_from: params.get('from')! } : {}), ...(params.get('to') ? { date_to: params.get('to')! } : {}), bank_account_id: id && /^[1-9]\d*$/.test(id) ? Number(id) : undefined }; });
  const [action, setAction] = useState<JournalAction>();
  useEffect(() => {
    const clear = () => { setAction(undefined); setQuery({}); setInclusionState(undefined); setUnallocatedDirection(undefined); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const canFilterUnallocated = UNALLOCATED_FIELDS.every(key => fieldAccess?.[key]?.read === "full");
  const listQuery = useMemo<CashEntriesQuery>(() => permittedCashQuery({
    bank_account_id: fieldAccess?.bank_account_id?.read === "full" ? query.bank_account_id : undefined,
    date_from: query.date_from,
    date_to: query.date_to,
    payer: query.payer,
    inclusion_state: canReadField(fieldAccess, "inclusion_state") ? inclusionState : undefined,
    ...(canFilterUnallocated && unallocatedDirection ? { direction: unallocatedDirection, unallocated_only: true } : {}),
  }, fieldAccess), [query, fieldAccess, inclusionState, canFilterUnallocated, unallocatedDirection]);
  const canRecordMisc = canEditField(fieldAccess, "purpose") && canEditField(fieldAccess, "evidence_reference");
  const canRecordIncome = canCreate && canEditField(fieldAccess, "income") && (canEditField(fieldAccess, "receivable_id") || canRecordMisc);
  const canRecordExpense = canCreate && canEditField(fieldAccess, "expense") && (canEditField(fieldAccess, "finance_approval_id") || canRecordMisc);
  return <>
    <SlottedScrollList title="现金日记账" showTitle={false} filters={<CashFilters
        compact
        showBank={fieldAccess?.bank_account_id?.read === "full"}
        canFilterDates={canReadField(fieldAccess, "business_date")}
        canFilterPayer={canReadField(fieldAccess, "payer")}
        value={query}
        onChange={setQuery}
        showGrain={false}
        actionsLabel="日记账操作"
        actions={(canRecordIncome || canRecordExpense || canImport) && <>
          {canRecordIncome && <Button type="primary" onClick={() => setAction("income")}>登记收入</Button>}
          {/* One primary action per toolbar: expense is promoted only when income cannot be recorded. */}
          {canRecordExpense && <Button type={canRecordIncome ? "default" : "primary"} onClick={() => setAction("expense")}>登记支出</Button>}
          {canImport && <Button onClick={() => setAction("import")}>导入流水</Button>}
        </>}
      >
        {canReadField(fieldAccess, "inclusion_state") && <Select id="cash-inclusion-filter" aria-label="筛选记账状态" allowClear placeholder="记账状态" value={inclusionState} onChange={setInclusionState} className="cash-journal-inclusion" options={[{ value: "PENDING_REVIEW", label: "待核对" }, { value: "POSTED", label: "已记账" }, { value: "EXCLUDED", label: "不计入资金" }]} />}
        {canFilterUnallocated && <Select id="cash-unallocated-filter" aria-label="筛选未关联收支" allowClear placeholder="关联筛选" value={unallocatedDirection} onChange={setUnallocatedDirection} className="cash-journal-inclusion" options={[{ value: "income", label: "未关联收入" }, { value: "expense", label: "未关联支出" }]} />}
      </CashFilters>}
      render={slots => <CashRecords pager={slots.pager} query={listQuery} canManage={canAllocate} journalView />} />
    {action === "import" && canImport && <BankImportWizard canViewBankAccounts={canViewBankAccounts} onClose={() => setAction(undefined)} onConfirmed={refreshJournal} />}
    {(action === "income" || action === "expense") && <CashJournalEditor canAllocate={canAllocate} fieldAccess={fieldAccess} key={action} open direction={action} canManage={canCreate} onClose={() => setAction(undefined)} onSaved={refreshJournal} onDenied={() => setAction(undefined)} />}
  </>;
}
