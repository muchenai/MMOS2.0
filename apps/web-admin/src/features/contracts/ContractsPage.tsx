import { canReadField } from "../../shared/finance/fieldAccess";
const Table = financeTable("contract");
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useEffect, useState } from 'react';
import { Button, Descriptions, Drawer, Input, Modal, Select, Space, Table as AntTable } from 'antd';
import { EntityListPage, FilterPanel, PageState } from '@mmos/ui';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { contractsApi } from './api';
import { ContractDetail } from './ContractDetail';
import { ContractSyncPanel } from './ContractSyncPanel';
import { hrApi, type LocalOnboardingContractRow } from '../hr/api';
import './contracts.css';

const signingLabels = { unknown: "待确认", unsigned: "签署中", signed: "已签署" };
const launchLabels = { launched: "已发起", needs_review: "待核对" };

export function OnboardingContracts({ navigate }: { navigate: (path: string) => void }) {
  const state = useResource(hrApi.localOnboardingContracts, { refreshOnPermissionsChanged: true });
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<LocalOnboardingContractRow["contract_status"]>();
  const [detailId, setDetailId] = useState<number>();
  const detail = state.data?.find(row => row.onboarding_id === detailId);
  const query = search.trim().toLowerCase();
  const rows = state.data?.filter(row =>
    (!query || row.recruitment_number?.toLowerCase().includes(query)) &&
    (!status || row.contract_status === status));
  return <EntityListPage title="人员合同管理" description="本地入职合同"
    actions={<Button aria-label="刷新入职合同" onClick={state.reload}>刷新</Button>}
    filters={<FilterPanel onClear={query || status ? () => { setSearch(""); setStatus(undefined); } : undefined}>
      <Input aria-label="搜索招聘编号" placeholder="搜索招聘编号" allowClear value={search}
        onChange={event => setSearch(event.target.value)} />
      <Select aria-label="筛选签署状态" placeholder="签署状态" allowClear value={status}
        style={{ width: 140 }} onChange={setStatus}
        options={Object.entries(signingLabels).map(([value, label]) => ({ value, label }))} />
    </FilterPanel>}>
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> :
      <AntTable<LocalOnboardingContractRow> rowKey="onboarding_id" loading={state.loading} dataSource={rows ?? []}
        locale={{ emptyText: query || status ? "没有符合条件的入职合同" : "暂无入职合同" }} columns={[
          { title: "姓名", dataIndex: "person_name", render: value => value || "—" },
          { title: "招聘编号", dataIndex: "recruitment_number", render: value => value || "—" },
          { title: "发起状态", render: (_, row) => launchLabels[row.launch_status] },
          { title: "签署状态", render: (_, row) => signingLabels[row.contract_status] },
          { title: "原件归档", render: (_, row) => row.contract_status === "signed" ? "待归档" : "—" },
          { title: "操作", render: (_, row) => <Space wrap>
            <Button type="link" onClick={() => setDetailId(row.onboarding_id)}>详情</Button>
            <Button type="link" onClick={() => navigate(`/hr/onboarding/${row.onboarding_id}`)}>查看入职办理</Button>
          </Space> },
        ]} />}
    {detail && <Modal open title="入职合同详情" footer={null} onCancel={() => setDetailId(undefined)}>
      <Descriptions column={1} items={[
        { key: "recruitment", label: "招聘编号", children: detail.recruitment_number || "—" },
        { key: "onboarding", label: "入职清单编号", children: detail.onboarding_id },
        { key: "task", label: "签署任务编号", children: detail.task_id || "待核对" },
        { key: "launch", label: "发起状态", children: launchLabels[detail.launch_status] },
        { key: "signing", label: "签署状态", children: signingLabels[detail.contract_status] },
        { key: "archive", label: "原件归档", children: detail.contract_status === "signed" ? "待归档" : "—" },
        ...(detail.launch_status === "needs_review" ? [{
          key: "next", label: "下一步", children: "先核对签署任务是否已生成，确认前请勿重复发起。",
        }] : []),
      ]} />
      <Button onClick={() => navigate(`/hr/onboarding/${detail.onboarding_id}`)}>查看入职办理</Button>
    </Modal>}
  </EntityListPage>;
}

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
