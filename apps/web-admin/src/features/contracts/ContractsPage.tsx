import { canReadField } from "../../shared/finance/fieldAccess";
const Table = financeTable("contract");
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useEffect, useState } from 'react';
import { Button, Drawer, Input, Space, } from 'antd';
import { EntityListPage, FilterPanel, PageState } from '@mmos/ui';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { contractsApi } from './api';
import { ContractDetail } from './ContractDetail';
import { ContractSyncPanel } from './ContractSyncPanel';
import './contracts.css';

export default function ContractsPage({ capabilities }: { capabilities: Capabilities }) {
  const [syncOpen, setSyncOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [type, setType] = useState('');
  const [status, setStatus] = useState('');
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<number>();
  const [revoked, setRevoked] = useState(false);
  const [permissionRevision, setPermissionRevision] = useState(0);
  const fieldAccess = capabilities.finance_fields?.contract;
  const effectiveType = canReadField(fieldAccess, "contract_type") ? type : "";
  const effectiveStatus = canReadField(fieldAccess, "status") ? status : "";
  const canSearch = ["name", "number"].some(key => canReadField(fieldAccess, key));
  const effectiveSearch = canSearch ? search : "";
  const canView = capabilities.contracts?.view === true;
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    if (!canView) return undefined;
    try {
      return await contractsApi.list({ search: effectiveSearch, type: effectiveType, status: effectiveStatus, offset, limit: 20 }, signal);
    } catch (error) {
      if (!signal.aborted && error instanceof ApiError && [401, 403].includes(error.status)) { setSelected(undefined); setRevoked(true); }
      throw error;
    }
  }, [canView, effectiveSearch, effectiveType, effectiveStatus, offset]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    const clear = () => { setSyncOpen(false); setSelected(undefined); setSearch(""); setType(""); setStatus(""); setOffset(0); setPermissionRevision(value => value + 1); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const { deny: denyState } = state;
  const denyAll = useCallback((error: Error) => { setSyncOpen(false); setSelected(undefined); setRevoked(true); denyState(error); }, [denyState]);
  if (revoked) return <PageState state="forbidden" />;
  const caps = capabilities.contracts ?? {};
  const canManage = caps.configure || caps.delete || caps.sync || caps.retry || caps.history;
  if (!canView && !canManage) return <PageState state="forbidden" />;
  return <div className="contracts"><EntityListPage title="合同管理" actions={canManage && <Button onClick={() => setSyncOpen(true)}>同步管理</Button>} filters={canView &&
    <FilterPanel><Space wrap>
      {canSearch && <Input aria-label="搜索合同" placeholder="搜索编号或名称" value={search} onChange={e => { setSearch(e.target.value); setOffset(0); }} />}
      {canReadField(fieldAccess, "contract_type") && <Input aria-label="合同类型" placeholder="合同类型" value={type} onChange={e => { setType(e.target.value); setOffset(0); }} />}
      {canReadField(fieldAccess, "status") && <Input aria-label="合同状态" placeholder="合同状态" value={status} onChange={e => { setStatus(e.target.value); setOffset(0); }} />}
      <Button onClick={state.reload}>刷新</Button>
    </Space></FilterPanel>
  }>
    {!canView ? <PageState state="empty" description="当前账号可管理合同同步，无合同台账查看权限。" /> : !state.data ? <ResourceState error={state.error} reload={state.reload} /> :
      <Table<Schema['ContractRow']> rowKey="id" dataSource={state.data.items} loading={state.loading} scroll={{ x: 1100 }}
        pagination={{ current: offset / 20 + 1, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: page => setOffset((page - 1) * 20) }}
        columns={[
          { title: '合同编号', dataIndex: 'number' },
          { title: '合同名称', render: (_, row) => <Button type="link" className="contract-name" onClick={() => setSelected(row.id)}>{row.name ?? '未提供'}</Button> },
          { title: '类型', dataIndex: 'contract_type' }, { title: '甲方', dataIndex: 'party_a' },
          { title: '乙方', dataIndex: 'party_b' }, { title: '状态', dataIndex: 'status' },
          { title: '到期日期', dataIndex: 'end_date' }, { title: '合同金额', dataIndex: 'amount', align: 'right', render: value => value ?? '未提供' },
        ]} />}
  </EntityListPage>
  {canManage && <Drawer title="同步管理" open={syncOpen} onClose={() => setSyncOpen(false)} size={960} destroyOnHidden>
    {syncOpen && <ContractSyncPanel key={permissionRevision} caps={caps} onDenied={denyAll} />}
  </Drawer>}
  {selected !== undefined && <ContractDetail id={selected} onClose={() => setSelected(undefined)} onDenied={denyAll} />}
  </div>;
}
