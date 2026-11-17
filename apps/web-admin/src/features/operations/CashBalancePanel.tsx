import { CashOpeningHistory } from './CashOpeningHistory';
import { CashReconciliationDialog } from './CashReconciliationDialog';
import type { ReactNode } from 'react';
import { useCallback, useState } from 'react';
import { Alert, Button, Descriptions, Space } from 'antd';
import { cashBalanceApi } from './cashBalanceApi';
import { useCashResource } from './useCashResource';
import { canReadField } from '../../shared/finance/fieldAccess';
import { formatCashDisplay } from './cashDisplay';

type Props = { renderLayout?: (summary: ReactNode, trend: ReactNode) => ReactNode; enabled?: boolean; dateFrom?: string; dateTo?: string; onReviewHistory?: (date?: string) => void };
export function CashBalancePanel({ enabled = false, ...props }: Props) {
  return enabled ? <LegacyBalance {...props} /> : props.renderLayout?.(null, null) ?? null;
}
function LegacyBalance({ dateFrom, dateTo, renderLayout }: Omit<Props, 'enabled'>) {
  const state = useCashResource(useCallback(signal => cashBalanceApi.historyBalance({ date_from: dateFrom, date_to: dateTo }, signal), [dateFrom, dateTo]), `${dateFrom}:${dateTo}`);
  const data = state.data;
  const [history, setHistory] = useState(false);
  const [reconciliations, setReconciliations] = useState(false);
  const summary = <section aria-label="旧总账历史"><Space><strong>旧总账历史</strong>{!!data?.opening_version && <Button onClick={() => setHistory(true)}>期初记录</Button>}{data?.can_view_reconciliations && <Button onClick={() => setReconciliations(true)}>核对记录</Button>}</Space>{history && <CashOpeningHistory onClose={() => setHistory(false)} />}{reconciliations && <CashReconciliationDialog onClose={() => setReconciliations(false)} />}{state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />}{data && <Descriptions items={(['opening_date', 'opening_amount', 'current_balance'] as const).map((key, index) => ({ key, label: ['原期初日期', '原期初余额', '历史余额'][index], children: !canReadField(data.field_access, key) ? '无权限' : data[key] == null ? '待核对' : key === 'opening_date' ? data[key] : formatCashDisplay(data[key]) }))} />}</section>;
  return renderLayout ? renderLayout(summary, null) : summary;
}
