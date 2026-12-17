import { useCallback, type ReactNode } from 'react';
import { Alert, Button, Modal } from 'antd';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { type OnPayrollDenied, usePayrollRead } from './monthlyTrialRequests';

export function TaxCorrectionContext({ month, expectedVersion, onClose, onDenied, children }: {
  month: string; expectedVersion?: number; onClose: () => void; onDenied: OnPayrollDenied;
  children: (version: number, revision: number) => ReactNode;
}) {
  const query = usePayrollRead(useCallback((signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/closing/status', {params: {query: {month}}, signal, cache: 'no-store'})), [month]), onDenied);
  const current = query.data;
  const previous = current?.history[0]?.version ?? 0;
  if (current && current.state !== 'LOCKED' && (expectedVersion === undefined || expectedVersion === previous)) return <>{children(previous, current.revision)}</>;
  return <Modal open title="核对反锁更正版本" onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>}>
    {query.error || !current ? <ResourceState error={query.error} reload={query.reload} /> : <Alert type="warning" showIcon title="未找到与本次更正相符的已反锁工资版本，不能确认更正税单。" />}
  </Modal>;
}
