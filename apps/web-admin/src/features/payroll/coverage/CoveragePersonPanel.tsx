import { useCallback } from 'react';
import { Table, Typography } from 'antd';
import { ResourceState } from '../../projects/ResourceState';
import { useResource } from '../../projects/useResource';
import { coverageApi } from './coverageApi';

export function CoveragePersonPanel({ personId }: { personId: number }) {
  const state = useResource(useCallback((signal: AbortSignal) => {
    const month = new Intl.DateTimeFormat('sv-SE', { year: 'numeric', month: '2-digit', timeZone: 'Asia/Shanghai' }).format(new Date());
    return coverageApi.desk('FUND', month, 0, signal, personId);
  }, [personId]), { refreshOnPermissionsChanged: true });
  const labels: Record<string, string> = { NONE: '未参保', ACTIVE: '在保', STOPPED: '已封存', DEFERRED: '暂缓待补缴' };
  return <section aria-label="公积金参保档案"><Typography.Title level={5}>公积金参保档案</Typography.Title>
    {state.data ? <Table size="small" rowKey="id" dataSource={state.data.profiles} pagination={false} locale={{ emptyText: '暂无公积金档案' }} columns={[
      { title: '缴存主体', dataIndex: 'entity_name' }, { title: '当前状态', dataIndex: 'state', render: (v: string) => labels[v] ?? v },
      { title: '缴存基数', dataIndex: 'base' },
      { title: '个人比例', dataIndex: 'personal_rate', render: (v: string | null) => (v ? `${v}%` : '—') },
      { title: '单位比例', dataIndex: 'employer_rate', render: (v: string | null) => (v ? `${v}%` : '—') },
      { title: '代缴说明', dataIndex: 'note' },
      { title: '缴存城市', dataIndex: 'city' }, { title: '账号尾号', dataIndex: 'account_tail' }, { title: '起缴月', dataIndex: 'start_month' }, { title: '封存月', dataIndex: 'stop_month' },
    ]} /> : <ResourceState error={state.error} reload={state.reload} />}
  </section>;
}
