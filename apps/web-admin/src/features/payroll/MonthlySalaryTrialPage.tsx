import { useCallback, useEffect, useState } from 'react';
import { PageState, ScrollableListPage } from '@mmos/ui';
import { Alert, Button, DatePicker, Descriptions, Grid, Input, Space, Table, Typography } from 'antd';
import dayjs from 'dayjs';
import { AUTH_EXPIRED_EVENT } from '../../shared/api/client';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ApiError, type Capabilities } from '../projects/api';
import { canOperate, PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { employmentTypeLabel } from '../hr/employmentTypeLabels';
import { canOpenTaxFiling, canViewMonthlyTrial } from './access';
import { TaxFiling } from './filing/TaxFiling';
import { ArrearsImport } from './ArrearsImport';
import { MonthlyAdjustmentModal } from './MonthlyAdjustmentModal';
import { MonthlyRateApprovalModal } from './MonthlyRateApprovalModal';
import { MonthlyReconciliation } from './MonthlyReconciliation';
import { monthlyTrialApi, type TrialRow } from './monthlyTrialApi';
import { DAY_COLUMN_CODES, MONEY_COLUMN_CODES, salaryIssueLabel, trialColumns } from './monthlyTrialColumns';
import { type OnPayrollDenied, usePayrollRead } from './monthlyTrialRequests';
import { formatPayrollDays, formatPayrollMoney, formatSourceRef } from './presentation';
import { StatutoryBatches } from './StatutoryBatches';

const pageSize = 20;
type TrialTab = 'trial' | 'finance' | 'filing';
type Access = { canReadTrial: boolean; canFile: boolean; canAdjust: boolean; canImportArrears: boolean; canManageImports: boolean; canConfirmImports: boolean; canCorrectTax: boolean };

function Cell({ row, code }: { row: TrialRow; code: string }) {
  const value = row.columns[code];
  if (code === 'AV') {
    if (row.source_refs?.tax_waiver) return <Typography.Text>已豁免</Typography.Text>;
    if (value == null && row.columns.AU != null) return Number(row.columns.AU) > 5000
      ? <Typography.Text strong type="danger">报税工资超过 5,000 元，个税未回填</Typography.Text>
      : <Typography.Text type="warning">个税待回填</Typography.Text>;
  }
  if (value == null) return <Typography.Text type="secondary">—</Typography.Text>;
  if (code === 'G') return <span>{employmentTypeLabel(value)}</span>;
  if (MONEY_COLUMN_CODES.has(code)) return <span>{formatPayrollMoney(value)}</span>;
  if (DAY_COLUMN_CODES.has(code)) return <span>{formatPayrollDays(value)}</span>;
  return <span>{value}</span>;
}

function RowDetails({ row }: { row: TrialRow }) {
  const adjustment = row.adjustment;
  const sourceItems = row.source_refs
    ? Object.entries(row.source_refs).map(([key, ref]) => formatSourceRef(key, String(ref)))
    : [];
  return <div className="mmos-expanded-row" style={{ width: '100%', maxWidth: '100%', overflowX: 'auto' }}>
    <Space orientation="vertical" size="small" style={{ width: '100%', maxWidth: '100%' }}>
      <Typography.Text style={{ whiteSpace: 'normal', overflowWrap: 'anywhere' }}>
        薪资标准版本：{row.profile_versions.map(v => `V${v}`).join(' → ') || '无有效版本'}
      </Typography.Text>
      {sourceItems.length > 0 && (
        <Typography.Text style={{ whiteSpace: 'normal', overflowWrap: 'anywhere' }}>
          数据来源：{sourceItems.join('；')}
        </Typography.Text>
      )}
      {row.missing_columns.length > 0 && (
        <Typography.Text style={{ whiteSpace: 'normal', overflowWrap: 'anywhere' }}>
          待补充项：{row.missing_columns.map(code => trialColumns[code] ?? '其他工资项目').join('、')}
        </Typography.Text>
      )}
      {row.issues.length > 0 && (
        <ul style={{ margin: '4px 0', paddingLeft: 20 }}>
          {row.issues.map((issue, idx) => <li key={`${idx}-${issue}`}>{salaryIssueLabel(issue)}</li>)}
        </ul>
      )}
      {adjustment && <Descriptions bordered size="small" column={{ xs: 1, sm: 2, md: 2 }} title={`已保存的薪资调整 V${row.adjustment_version}`} items={[
        { key: 'reason', label: '调整原因', children: adjustment.reason }, { key: 'approval', label: '审批依据或单号', children: adjustment.approval_ref || '—' },
        { key: 'arrears', label: '补发计算说明', children: adjustment.arrears_formula || '—' }, { key: 'taxable', label: '补发应报税计算说明', children: adjustment.taxable_arrears_formula || '—' },
      ]} />}
      <Descriptions
        size="small"
        bordered
        column={{ xs: 1, sm: 2, md: 3, lg: 3 }}
        style={{ width: '100%', tableLayout: 'fixed' }}
        styles={{ label: { whiteSpace: 'nowrap', width: 120 }, content: { minWidth: 0, overflowWrap: 'anywhere', whiteSpace: 'normal' } }}
        items={Object.entries(trialColumns).map(([code, title]) => ({ key: code, label: title, children: <Cell row={row} code={code} /> }))}
      />
    </Space>
  </div>;
}

function TrialRows({ month, employeeNo, page, onPage, canAdjust, onDenied }: {
  month: string; employeeNo: string; page: number; onPage: (page: number) => void; canAdjust: boolean; onDenied: OnPayrollDenied;
}) {
  const state = usePayrollRead(useCallback((signal: AbortSignal) => monthlyTrialApi.trial({
    month, employee_no: employeeNo || undefined, offset: (page - 1) * pageSize, limit: pageSize,
  }, signal), [month, employeeNo, page]), onDenied);
  const [editing, setEditing] = useState<number>();
  const [approvingRate, setApprovingRate] = useState<number>();
  const fixedRight = Grid.useBreakpoint().lg ? 'right' as const : undefined;
  const data = state.data;
  if (state.error || !data) return <ResourceState error={state.error} reload={state.reload} />;
  if (data.state === 'NOT_SEALED') return <div className="erp-scroll-list-scroll-body">
    <Alert showIcon type="info" title={`${month} 的月度考勤尚未确认锁定`} description="考勤确认完成后可查看本月试算明细。" />
  </div>;
  const selected = data.items.find(row => row.person_id === editing);
  const rateSelected = data.items.find(row => row.person_id === approvingRate);
  return <div className="erp-scroll-list-scroll-body">
    <Alert showIcon type="warning" title={data.state === 'EMPTY' ? '本月考勤已确认锁定，暂无明细' : `本月试算草稿（考勤版本 V${data.cycle_version}）`} description={<>
      <div>考勤锁定时间：{formatDateTime(data.sealed_at)}。横线（—）表示待补或不适用。</div>
      {data.missing_sources.map(text => <div key={text}>{salaryIssueLabel(text)}</div>)}
    </>} />
    <Table<TrialRow> size="small" rowKey="person_id" dataSource={data.items} scroll={{ x: 1780 }}
      locale={{ emptyText: '未找到匹配人员' }}
      pagination={{ current: page, pageSize, total: data.total, showSizeChanger: false, onChange: onPage }}
      columns={[
        { title: '员工编号', dataIndex: 'employee_no', width: 160, onCell: () => ({ style: { whiteSpace: 'nowrap' } }) },
        { title: '姓名', dataIndex: 'name', width: 96 },
        ...['L', 'M', 'O', 'P', 'AA', 'AD', 'AF', 'AG', 'AU', 'AV', 'BA'].map(code => ({
          title: trialColumns[code], key: code, align: 'right' as const,
          render: (_: unknown, row: TrialRow) => <Cell row={row} code={code} />,
        })),
        { title: trialColumns.BB, key: 'BB', width: 136, align: 'right', fixed: fixedRight, render: (_, row) => <Cell row={row} code="BB" /> },
        { title: '核对提示', width: 92, fixed: fixedRight, render: (_, row) => `${row.issues.length} 项` },
        ...(canAdjust ? [{
          title: '操作', key: 'adjust', width: 132, fixed: fixedRight,
          render: (_: unknown, row: TrialRow) => (
            <Space wrap>
              <Button size="small" onClick={() => setEditing(row.person_id)}>调整薪资</Button>
              {(row.rate_segments?.length ?? 0) > 1 && <Button size="small" onClick={() => setApprovingRate(row.person_id)}>分段计薪核定</Button>}
            </Space>
          ),
        }] : []),
      ]} expandable={{ expandedRowRender: row => <RowDetails row={row} /> }} />
    {canAdjust && selected && <MonthlyAdjustmentModal key={`${selected.person_id}/${selected.adjustment_version}`} row={selected} month={month}
      onClose={() => setEditing(undefined)} onReload={() => { setEditing(undefined); state.reload(); }} onDenied={onDenied} />}
    {canAdjust && rateSelected && <MonthlyRateApprovalModal key={`${rateSelected.person_id}/${rateSelected.rate_approval_version ?? 0}`} row={rateSelected} month={month}
      onClose={() => setApprovingRate(undefined)} onReload={() => { setApprovingRate(undefined); state.reload(); }} onDenied={onDenied} />}
  </div>;
}

function TrialWorkspace({ month, onMonth, tab, onTab, canReadTrial, canFile, canAdjust, canImportArrears, canManageImports, canConfirmImports, canCorrectTax, onDenied }: Access & {
  month: string; onMonth: (month: string) => void; tab: TrialTab; onTab: (tab: TrialTab) => void; onDenied: OnPayrollDenied;
}) {
  const [input, setInput] = useState('');
  const [employeeNo, setEmployeeNo] = useState('');
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [confirmedBatch, setConfirmedBatch] = useState<number>();
  const [showReconciliation, setShowReconciliation] = useState(false);
  const tabs = [
    ...(canReadTrial ? [{ key: 'trial', label: '月薪明细' }] : []),
    ...(canFile ? [{ key: 'filing', label: '报税准备' }] : []),
    ...(canReadTrial && (canManageImports || canConfirmImports) ? [{ key: 'finance', label: '个税结果与公积金导入' }] : []),
  ];
  return <ScrollableListPage title="月薪试算" activeKey={tab}
    tabs={tabs.length > 1 || canFile ? tabs : undefined}
    onTabChange={key => { setShowReconciliation(false); setConfirmedBatch(undefined); onTab(key === 'finance' || key === 'filing' ? key : 'trial'); }}
    actions={tab === 'trial' && <Space wrap>
      {canImportArrears && <ArrearsImport month={month} onDenied={onDenied} onImported={() => setRevision(n => n + 1)} />}
      <Button onClick={() => setShowReconciliation(true)}>整月汇总核对</Button><Button onClick={() => setRevision(n => n + 1)}>刷新</Button></Space>}
    filters={<Space wrap>
      <DatePicker picker="month" aria-label="工资归属月" allowClear={false} value={dayjs(`${month}-01`)} onChange={value => { if (value) onMonth(value.format('YYYY-MM')); }} />
      {tab === 'trial' && <Input.Search aria-label="员工编号" placeholder="请输入完整员工编号" allowClear maxLength={64} value={input}
        onChange={event => setInput(event.target.value)} onSearch={value => { setEmployeeNo(value.trim()); setPage(1); }} />}
    </Space>}>
    {tab === 'filing' ? <TaxFiling month={month} onDenied={onDenied} /> : tab === 'finance' ? <StatutoryBatches month={month} canManage={canManageImports} canConfirm={canConfirmImports} canCorrect={canCorrectTax} onDenied={onDenied}
      onConfirmed={batchId => { setConfirmedBatch(batchId); onTab('trial'); }} /> : <>
      {confirmedBatch !== undefined && <Alert type="success" showIcon title={`财务批次 #${confirmedBatch} 已确认导入`} description="已重新查询本月工资试算。" />}
      <TrialRows key={`${employeeNo}/${page}/${revision}`} month={month} employeeNo={employeeNo} page={page} onPage={setPage} canAdjust={canAdjust} onDenied={onDenied} />
      {showReconciliation && <MonthlyReconciliation month={month} onClose={() => setShowReconciliation(false)} onDenied={onDenied} />}
    </>}
  </ScrollableListPage>;
}

export default function MonthlySalaryTrialPage({ capabilities }: { capabilities: Capabilities }) {
  const [month, setMonth] = useState(() => dayjs().subtract(1, 'month').format('YYYY-MM'));
  const [tab, setTab] = useState<TrialTab>('trial');
  const [denied, setDenied] = useState<Error>();
  const [revision, setRevision] = useState(0);
  const canImportArrears = canOperate(capabilities, 'payroll.import_salary_arrears');
  const canAdjust = canOperate(capabilities, 'payroll.manage_monthly_salary_adjustments');
  const canManageImports = canOperate(capabilities, 'payroll.manage_statutory_imports');
  const canCorrectTax = canOperate(capabilities, 'payroll.correct_statutory_tax');
  const canConfirmImports = canOperate(capabilities, 'payroll.confirm_statutory_imports');
  useEffect(() => {
    const refresh = () => setRevision(n => n + 1);
    const expire = () => setDenied(new ApiError(401, undefined));
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
    window.addEventListener(AUTH_EXPIRED_EVENT, expire);
    return () => {
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
      window.removeEventListener(AUTH_EXPIRED_EVENT, expire);
    };
  }, []);
  const canReadTrial = canViewMonthlyTrial(capabilities);
  const canFile = canOpenTaxFiling(capabilities);
  if (!canReadTrial && !canFile) return <PageState state="forbidden" />;
  if (denied) return <ResourceState error={denied} reload={() => setDenied(undefined)} />;
  const activeTab = !canReadTrial || (tab === 'filing' && canFile) ? 'filing'
    : tab === 'finance' && (canManageImports || canConfirmImports) ? 'finance' : 'trial';
  const filingAccess = ['prepare_tax_filing', 'export_tax_filing', 'confirm_tax_compensation']
    .map(code => canOperate(capabilities, 'payroll.' + code)).join('/');
  return <TrialWorkspace key={`${month}/${canReadTrial}/${filingAccess}/${canAdjust}/${canImportArrears}/${canManageImports}/${canConfirmImports}/${canCorrectTax}/${revision}`}
    month={month} onMonth={setMonth} tab={activeTab} canReadTrial={canReadTrial} canFile={canFile} onTab={setTab}
    canAdjust={canAdjust} canImportArrears={canImportArrears} canManageImports={canManageImports} canConfirmImports={canConfirmImports} canCorrectTax={canCorrectTax} onDenied={setDenied} />;
}
