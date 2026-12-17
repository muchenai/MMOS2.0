import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Collapse, Descriptions, Drawer, Pagination, Space, Spin, Table, Tag, Typography } from 'antd';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useResource } from '../projects/useResource';
import { incentiveApi, type IncentivePlan } from './api';
import { formatAttachmentSize, incentiveTime, officialIncentiveEntry } from './presentation';
import './project-incentives.css';

export function IncentiveReadState({ error, reload }: { error?: Error; reload: () => void }) {
  if (!error) return <Spin aria-label="正在加载激励方案" />;
  const denied = error instanceof ApiError && [403, 404].includes(error.status);
  return <Alert showIcon type={denied ? 'info' : 'error'} title={denied ? '暂无激励方案查看权限' : error.message} action={<Button onClick={reload}>重新加载</Button>} />;
}

const statuses: Record<string, string> = { APPROVED: '已通过', REJECTED: '已拒绝', CANCELED: '已撤销', DELETED: '已删除', PENDING: '审批中', UNKNOWN: '状态待确认' };
export function IncentiveStatus({ plan }: { plan: IncentivePlan }) {
  const syncLabels: Record<string, string> = { PENDING: '等待同步', FAILED: '同步失败', PARTIAL: '部分附件未同步', PROCESSING: '正在同步' };
  return <Space wrap><Tag color={plan.is_current && plan.source_status === 'APPROVED' ? 'green' : 'default'}>{statuses[plan.source_status] ?? '状态待确认'}</Tag>{!plan.is_current && <Tag>已失效</Tag>}{plan.sync_status && !['SUCCEEDED', 'COMPLETE'].includes(plan.sync_status) && <Tag color="warning">{syncLabels[plan.sync_status] ?? '同步状态待确认'}</Tag>}</Space>;
}

export function ProjectIncentivePlans({ projectId, onDenied }: { projectId: number; onDenied: (error: Error) => void }) {
  const [page, setPage] = useState(1);
  return <PlanPage key={`${projectId}:${page}`} projectId={projectId} page={page} setPage={setPage} onDenied={onDenied} />;
}

function PlanPage({ projectId, page, setPage, onDenied }: { projectId: number; page: number; setPage: (page: number) => void; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.plans(projectId, (page - 1) * 20, signal), [projectId, page]), { refreshOnPermissionsChanged: true });
  const [selected, setSelected] = useState<number>();
  useEffect(() => {
    const close = () => setSelected(undefined);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  useEffect(() => { if (state.error instanceof ApiError && state.error.status === 401) onDenied(state.error); }, [state.error, onDenied]);
  return <section className="project-documents-panel incentive-plan-panel" aria-label="激励方案">
    <header className="project-documents-panel-heading">
      <h3>激励方案</h3>
      {state.data && <Typography.Text type="secondary">{state.data.total} 份</Typography.Text>}
    </header>
    <div className="incentive-plans">
      {!state.data ? <IncentiveReadState error={state.error} reload={state.reload} /> : !state.data.total
        ? <Typography.Text type="secondary">暂无已归档激励方案</Typography.Text>
        : <>
          <div className="incentive-plan-columns" aria-hidden><span>方案编号</span><span>状态</span><span>执行日期</span></div>
          <ul className="incentive-plan-list">{state.data.items.map(plan => <li key={plan.id}>
            <Button type="link" onClick={() => setSelected(plan.id)}>{plan.serial_number || `方案 #${plan.id}`}</Button>
            <IncentiveStatus plan={plan} />
            <time className="incentive-plan-date" dateTime={plan.execution_date || undefined}><span>执行日期 </span>{plan.execution_date || '未提供'}</time>
          </li>)}</ul>
          {(state.data.total > 20 || page > 1) && <Pagination size="small" current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} />}
        </>}
      {state.data && selected !== undefined && <IncentivePlanDrawer planId={selected} onClose={() => setSelected(undefined)} onDenied={error => { if (error instanceof ApiError && error.status === 401) onDenied(error); else state.deny(error); }} />}
    </div>
  </section>;
}

export function IncentivePlanDrawer({ planId, onClose, onDenied }: { planId: number; onClose: () => void; onDenied?: (error: Error) => void }) {
  return <Drawer title="激励方案详情" open onClose={onClose} size={680} destroyOnHidden className="incentive-drawer"><PlanDetail key={planId} planId={planId} onDenied={onDenied} /></Drawer>;
}

function PlanDetail({ planId, onDenied }: { planId: number; onDenied?: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.detail(planId, signal), [planId]), { refreshOnPermissionsChanged: true });
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error); }, [state.error, onDenied]);
  if (!state.data) return <IncentiveReadState error={state.error} reload={state.reload} />;
  const plan = state.data;
  const sourceEntry = officialIncentiveEntry(plan.source_entry_url);
  const groups = [{ key: 'rules', name: '激励考核细则' }, { key: 'financial', name: '理论利润率测算表' }, { key: 'supplemental', name: '补充附件' }];
  return <div className="incentive-detail">
    <IncentiveStatus plan={plan} />
    {sourceEntry && <a href={sourceEntry} target="_blank" rel="noreferrer">在飞书查看审批</a>}
    {plan.sync_reason && <Alert showIcon type="warning" title="同步尚未完成" description={plan.sync_reason} />}
    <Descriptions column={1} items={[
      { key: 'number', label: '审批编号', children: plan.serial_number || '—' },
      { key: 'project', label: '审批单项目名', children: plan.source_project_name },
      { key: 'date', label: '执行开始日期', children: plan.execution_date || '—' },
      { key: 'applicant', label: '申请人', children: plan.applicant_name || '—' },
      { key: 'approved', label: '审批通过时间', children: incentiveTime(plan.approved_at) },
    ]} />
    {groups.map(group => <section key={group.key} aria-label={group.name}>
      <Typography.Title level={5}>{group.name}</Typography.Title>
      <ul className="incentive-attachment-list">{plan.attachments.filter(file => file.group === group.key).map(file => {
        const expected = `/api/v1/integrations/project-incentives/plans/${plan.id}/attachments/${file.id}`;
        const downloadable = plan.is_current && plan.source_status === 'APPROVED' && file.status === 'READY' && file.download_url === expected;
        const sizeText = formatAttachmentSize(file.size);
        return <li key={file.id}>{downloadable ? <FilePreviewLink planId={plan.id} attachmentId={file.id} label={file.name} /> : <span>{file.name}（暂不可下载）</span>}{sizeText ? <> <Typography.Text type="secondary">{sizeText}</Typography.Text></> : null}</li>;
      })}</ul>
      {!plan.attachments.some(file => file.group === group.key) && <Typography.Text type="secondary">{group.key === 'rules' ? '暂无可用附件' : '暂无可查看附件（需敏感附件权限）'}</Typography.Text>}
    </section>)}
    {plan.history.length > 0 && (
      <Collapse
        size="small"
        items={[
          {
            key: 'history',
            label: `变更记录（${plan.history.length}）`,
            children: (
              <Table
                rowKey="version"
                size="small"
                pagination={false}
                dataSource={plan.history}
                scroll={{ x: 420 }}
                columns={[
                  { title: '审批状态', dataIndex: 'source_status', width: 110, render: (value: string) => statuses[value] ?? '状态待确认' },
                  { title: '项目名称', dataIndex: 'source_project_name' },
                  { title: '记录时间', dataIndex: 'recorded_at', width: 150, render: incentiveTime },
                ]}
              />
            ),
          },
        ]}
      />
    )}
  </div>;
}
