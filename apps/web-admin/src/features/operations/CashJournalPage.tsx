import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { canEditField, canReadField, permittedCashQuery, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Button, Select } from "antd";
import dayjs from "dayjs";
import { SlottedScrollList } from "../../shared/finance/scrollListSlots";
import { financePageFromParams } from "../../shared/navigation/financeNavigation";
import { useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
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

type InclusionState = NonNullable<CashEntriesQuery["inclusion_state"]>;
type CashJournalState = {
  inclusionState?: InclusionState;
  query: CashQuery;
  page: number;
  presetName: string;
};

const CASH_OWNED_PARAMS = ["state", "bank_account_id", "from", "to", "payer", "cash_page"] as const;
const VALID_INCLUSION_STATES: readonly InclusionState[] = ["PENDING_REVIEW", "POSTED", "EXCLUDED"];
const VALID_PRESETS = ["custom", "today", "month", "year", "all"] as const;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function validDate(value: string | null | undefined): string | undefined {
  return value && ISO_DATE.test(value) && dayjs(value).isValid() ? value : undefined;
}

function validInclusionState(value: unknown): InclusionState | undefined {
  return typeof value === "string" && (VALID_INCLUSION_STATES as readonly string[]).includes(value)
    ? (value as InclusionState)
    : undefined;
}

function normalizeCashJournalState(raw: unknown, fallback: CashJournalState): CashJournalState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Record<string, unknown>;
  const rawQuery = candidate.query && typeof candidate.query === "object"
    ? (candidate.query as Record<string, unknown>)
    : undefined;
  const bankId = typeof rawQuery?.bank_account_id === "number" && Number.isSafeInteger(rawQuery.bank_account_id) && rawQuery.bank_account_id > 0
    ? rawQuery.bank_account_id
    : undefined;
  const query: CashQuery = {
    bank_account_id: bankId,
    date_from: validDate(typeof rawQuery?.date_from === "string" ? rawQuery.date_from : undefined),
    date_to: validDate(typeof rawQuery?.date_to === "string" ? rawQuery.date_to : undefined),
    payer: typeof rawQuery?.payer === "string" && rawQuery.payer.trim() ? rawQuery.payer.trim() : undefined,
    grain: rawQuery?.grain === "month" ? "month" : rawQuery?.grain === "day" ? "day" : undefined,
  };
  const page = typeof candidate.page === "number" && Number.isSafeInteger(candidate.page) && candidate.page > 0
    ? candidate.page
    : 1;
  const presetName = typeof candidate.presetName === "string" && (VALID_PRESETS as readonly string[]).includes(candidate.presetName)
    ? candidate.presetName
    : "custom";
  return {
    inclusionState: validInclusionState(candidate.inclusionState),
    query,
    page,
    presetName,
  };
}

const refreshJournal = () => window.dispatchEvent(new Event("cash-journal:changed"));

export function CashJournalPage({ fieldAccess, canCreate = false, canAllocate = false, canImport = false, canViewBankAccounts = false }: CashJournalProps) {
  const defaultState = useMemo<CashJournalState>(
    () => ({ inclusionState: undefined, query: initialCashQuery(), page: 1, presetName: "custom" }),
    [],
  );
  const [journalState, setJournalState, resetJournalState] = useUrlSyncedPersistedState<CashJournalState>({
    slotKey: "finance.cashJournal",
    defaultValue: defaultState,
    ownedParams: CASH_OWNED_PARAMS,
    readFromUrl: (params) => {
      const inclusionState = validInclusionState(params.get("state"));
      const id = params.get("bank_account_id");
      const payer = params.get("payer")?.trim() || undefined;
      return {
        inclusionState,
        query: {
          date_from: validDate(params.get("from")),
          date_to: validDate(params.get("to")),
          bank_account_id: id && /^[1-9]\d*$/.test(id) ? Number(id) : undefined,
          payer,
        },
        page: financePageFromParams(params, "cash_page"),
        presetName: "custom",
      };
    },
    writeToUrl: (value, params) => {
      if (value.inclusionState) params.set("state", value.inclusionState);
      if (value.query.bank_account_id) params.set("bank_account_id", String(value.query.bank_account_id));
      if (value.query.date_from) params.set("from", value.query.date_from);
      if (value.query.date_to) params.set("to", value.query.date_to);
      if (value.query.payer) params.set("payer", value.query.payer);
      if (value.page > 1) params.set("cash_page", String(value.page));
    },
    normalize: normalizeCashJournalState,
  });
  const { inclusionState, query, page, presetName } = journalState;
  const [action, setAction] = useState<JournalAction>();
  useEffect(() => {
    const clear = () => {
      setAction(undefined);
      setJournalState({ inclusionState: undefined, query: {}, page: 1, presetName: "custom" });
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, [setJournalState]);
  const handleQueryChange = useCallback((nextQuery: CashQuery) => {
    setJournalState(prev => ({ ...prev, query: nextQuery, page: 1 }));
  }, [setJournalState]);
  const handleInclusionChange = useCallback((nextInclusion: InclusionState | undefined) => {
    setJournalState(prev => ({ ...prev, inclusionState: nextInclusion, page: 1 }));
  }, [setJournalState]);
  const handlePageChange = useCallback((nextPage: number) => {
    setJournalState(prev => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
  }, [setJournalState]);
  const handlePresetChange = useCallback((nextPreset: string) => {
    setJournalState(prev => ({ ...prev, presetName: nextPreset }));
  }, [setJournalState]);
  const showBank = fieldAccess?.bank_account_id?.read === "full";
  const canFilterDates = canReadField(fieldAccess, "business_date");
  const canFilterPayer = canReadField(fieldAccess, "payer");
  const canFilterInclusion = canReadField(fieldAccess, "inclusion_state");
  const hasActiveFilters = Boolean(
    (canFilterInclusion && inclusionState) ||
    (showBank && query.bank_account_id) ||
    (canFilterPayer && query.payer) ||
    (canFilterDates && (query.date_from !== defaultState.query.date_from || query.date_to !== defaultState.query.date_to)),
  );
  const listQuery = useMemo(() => permittedCashQuery({ bank_account_id: showBank ? query.bank_account_id : undefined, date_from: query.date_from, date_to: query.date_to, payer: query.payer, inclusion_state: canFilterInclusion ? inclusionState : undefined }, fieldAccess), [query, fieldAccess, inclusionState, showBank, canFilterInclusion]);
  const canRecordMisc = canEditField(fieldAccess, "purpose") && canEditField(fieldAccess, "evidence_reference");
  const canRecordIncome = canCreate && canEditField(fieldAccess, "income") && (canEditField(fieldAccess, "receivable_id") || canRecordMisc);
  const canRecordExpense = canCreate && canEditField(fieldAccess, "expense") && (canEditField(fieldAccess, "finance_approval_id") || canRecordMisc);
  return <>
    <SlottedScrollList title="现金日记账" showTitle={false} filters={<CashFilters
        compact
        showBank={showBank}
        canFilterDates={canFilterDates}
        canFilterPayer={canFilterPayer}
        value={query}
        onChange={handleQueryChange}
        presetName={presetName}
        onPresetChange={handlePresetChange}
        showClear={hasActiveFilters}
        onClear={resetJournalState}
        showGrain={false}
        actionsLabel="日记账操作"
        actions={(canRecordIncome || canRecordExpense || canImport) && <>
          {canRecordIncome && <Button type="primary" onClick={() => setAction("income")}>登记收入</Button>}
          {/* One primary action per toolbar: expense is promoted only when income cannot be recorded. */}
          {canRecordExpense && <Button type={canRecordIncome ? "default" : "primary"} onClick={() => setAction("expense")}>登记支出</Button>}
          {canImport && <Button onClick={() => setAction("import")}>导入流水</Button>}
        </>}
      >
        {canFilterInclusion && <Select id="cash-inclusion-filter" aria-label="筛选记账状态" allowClear placeholder="记账状态" value={inclusionState} onChange={handleInclusionChange} className="cash-journal-inclusion" options={[{ value: "PENDING_REVIEW", label: "待核对" }, { value: "POSTED", label: "已记账" }, { value: "EXCLUDED", label: "不计入资金" }]} />}
      </CashFilters>}
      render={slots => <CashRecords pager={slots.pager} query={listQuery} page={page} onPageChange={handlePageChange} canManage={canAllocate} journalView />} />
    {action === "import" && canImport && <BankImportWizard canViewBankAccounts={canViewBankAccounts} onClose={() => setAction(undefined)} onConfirmed={refreshJournal} />}
    {(action === "income" || action === "expense") && <CashJournalEditor canAllocate={canAllocate} fieldAccess={fieldAccess} key={action} open direction={action} canManage={canCreate} onClose={() => setAction(undefined)} onSaved={refreshJournal} onDenied={() => setAction(undefined)} />}
  </>;
}
