import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { canEditField, canReadField, permittedCashQuery, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useEffect, useMemo, useState } from "react";
import { Alert, Button, Space, Typography } from "antd";
import { PageHeader } from "@mmos/ui";
import { CashFilters } from "./CashFilters";
import { initialCashQuery } from "./cashDates";
import { CashJournalEditor } from "./CashJournalEditor";
import { CashRecords } from "./CashRecords";
import "./cash.css";

export function CashJournalPage({ fieldAccess, canCreate = false, canAllocate = false, navigate }: { fieldAccess?: FieldAccessMap; canCreate?: boolean; canAllocate?: boolean; navigate: (path: string) => void }) {
  const [query, setQuery] = useState(initialCashQuery);
  const [create, setCreate] = useState<"income" | "expense">();
  useEffect(() => {
    const clear = () => { setCreate(undefined); setQuery({}); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const listQuery = useMemo(() => permittedCashQuery({ date_from: query.date_from, date_to: query.date_to, payer: query.payer }, fieldAccess), [query, fieldAccess]);
  return <section aria-label="现金日记账" className="cash-overview cash-journal-page">
    <PageHeader title="日记账" back={{ label: "返回工作台", onClick: () => navigate("/") }} />
    <Alert type="info" showIcon title="期初待确认" description="实际收付按发生日期登记。余额将在历史日记账和期初资料核对后计算；业务关联只分配已有收支。" />
    <CashFilters canFilterDates={canReadField(fieldAccess, "business_date")} canFilterPayer={canReadField(fieldAccess, "payer")} value={query} onChange={setQuery} showGrain={false} />
    <section className="erp-table-region cash-journal-records" aria-label="日记账列表">
      <div className="cash-journal-toolbar" role="toolbar" aria-label="日记账操作">
        <Typography.Title level={5}>收支记录</Typography.Title>
        {canCreate && <Space wrap>
          {canEditField(fieldAccess, "income") && canEditField(fieldAccess, "receivable_id") && <Button type="primary" onClick={() => setCreate("income")}>登记收入</Button>}
          {canEditField(fieldAccess, "expense") && canEditField(fieldAccess, "finance_approval_id") && <Button type="primary" onClick={() => setCreate("expense")}>登记支出</Button>}
        </Space>}
      </div>
      <CashRecords query={listQuery} canManage={canAllocate} />
    </section>
    {create && <CashJournalEditor fieldAccess={fieldAccess} key={create} open direction={create} canManage={canCreate} onClose={() => setCreate(undefined)} onSaved={() => window.dispatchEvent(new Event("cash-journal:changed"))} onDenied={() => setCreate(undefined)} />}
  </section>;
}
