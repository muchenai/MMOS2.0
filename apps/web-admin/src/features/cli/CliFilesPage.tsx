import { useEffect, useState } from 'react';
import { Alert, Button, Card, Empty, Grid, Modal, Space, Spin, Table, Typography } from 'antd';
import { ObjectDetailPage } from '@mmos/ui';
import type { components } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { spaLinkProps } from '../../shared/navigation/spaLink';
import { cliErrorMessage, cliFailure } from './presentation';

type CleanupFile = components['schemas']['CleanupFile'];
const statusLabels: Record<string, string> = {
  CANDIDATE: '待确认', REQUESTED: '已请求删除', DELETING: '删除中', DELETED: '已删除', DELETE_FAILED: '删除失败',
};
const purposeLabels: Record<string, string> = {
  EVIDENCE: '验收依据截图', ACCEPTANCE: '验收文件', PROFIT: '报价文件', SIGNING: '签单文件', INVOICE: '发票',
};
const cleanupErrors: Record<string, string> = {
  STORAGE_DELETE_FAILED: '存储删除失败，请稍后刷新核实后台重试结果。',
  AUTHORIZATION_REVOKED: '当前项目权限已失效，清理暂未完成。',
  FILE_PROTECTED: '文件已受业务引用保护，清理未完成。',
  RETRIES_EXHAUSTED: '后台重试次数已用尽，请联系管理员核查。',
};
function CleanupError({ code }: { code: string }) {
  if (!code) return null;
  return <div><Typography.Text type="danger">{cleanupErrors[code] ?? '清理未完成，请联系管理员核查。'}</Typography.Text><div><Typography.Text code>{code}</Typography.Text></div></div>;
}
export function CliFilesPage({ navigate }: { navigate?: (path: string) => void } = {}) {
  const screens = Grid.useBreakpoint();
  const [items, setItems] = useState<CleanupFile[]>([]);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<CleanupFile>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void erpApi.GET('/api/v1/integrations/cli-files', { signal: controller.signal }).then(({ data, response }) => {
      if (controller.signal.aborted) return;
      if (!response.ok || !data) throw new Error('load');
      setItems(data.items); setError('');
    }).catch(() => { if (!controller.signal.aborted) setError('无法读取本人 CLI 文件，请重试。'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [retry]);
  async function confirm() {
    if (!selected || busy || loading) return;
    setBusy(true); setError('');
    try {
      const { data, error: failure, response } = await erpApi.POST('/api/v1/integrations/cli-files/{file_id}/confirm', {
        params: { path: { file_id: selected.file_id } },
      });
      if (!response.ok || !data) throw new Error(cliFailure(failure));
      setItems(rows => rows.map(row => row.file_id === data.file_id ? { ...row, status: data.status } : row));
      setSelected(undefined);
    } catch (cause) {
      setError(`确认失败：${cliErrorMessage(cause)}。请刷新核实状态。`);
      setSelected(undefined);
    } finally { setBusy(false); }
  }
  return <ObjectDetailPage
    title="我的 CLI 文件清理"
    description="核对本人 CLI 上传的闲置文件，并明确确认清理。"
    back={navigate ? { label: '返回我的账号', onClick: () => navigate('/account') } : undefined}
    actions={<Button {...spaLinkProps('/account', navigate)}>返回我的账号</Button>}
  >
    <Card>
      <Space orientation="vertical" size={16} style={{ width: '100%', minWidth: 0 }}>
        <Alert type="info" title="候选文件已就绪满 24 小时且当前无业务引用。" description="按当前账号的项目权限展示本人候选及清理记录。确认后后台删除文件，操作不可恢复。刷新可查看后台处理状态。" />
        <Button disabled={loading || busy} onClick={() => { setLoading(true); setRetry(value => value + 1); }}>刷新</Button>
        {error && <Alert type="error" title={error} />}
        {screens.lg === false ? <Spin spinning={loading}><div aria-label="本人 CLI 文件">
          {items.length === 0 && <Empty description="暂无可清理的本人 CLI 文件。" />}
          {items.map(row => <section key={row.file_id} style={{ padding: '16px 0', borderBottom: '1px solid #e8edf3' }}>
            <Typography.Text strong style={{ overflowWrap: 'anywhere' }}>{row.original_name}</Typography.Text>
            <div><Typography.Text type="secondary">#{row.file_id} · 项目 #{row.project_id} · {purposeLabels[row.purpose] ?? row.purpose} · {row.size.toLocaleString()} B</Typography.Text></div>
            <div><Typography.Text type="secondary">就绪 {row.ready_at ? formatDateTime(row.ready_at) : '—'}</Typography.Text></div>
            <Space wrap style={{ justifyContent: 'space-between', width: '100%', marginTop: 8 }}>
              <span>{statusLabels[row.status] ?? row.status}</span>
              <Button danger aria-label={`清理 ${row.original_name}`} disabled={loading || busy || row.status !== 'CANDIDATE'} onClick={() => setSelected(row)}>清理</Button>
            </Space>
            <CleanupError code={row.error_code} />
          </section>)}
        </div></Spin> : <Table<CleanupFile> rowKey="file_id" dataSource={items} loading={loading} scroll={{ x: 850 }} pagination={{ pageSize: 10 }}
          locale={{ emptyText: '暂无可清理的本人 CLI 文件。' }} columns={[
            { title: '文件', dataIndex: 'original_name', width: 220, render: (name: string, row) => <><div style={{ overflowWrap: 'anywhere' }}>{name}</div><Typography.Text type="secondary">#{row.file_id} · {purposeLabels[row.purpose] ?? row.purpose}</Typography.Text></> },
            { title: '项目', dataIndex: 'project_id', render: (id: number) => `#${id}` },
            { title: '大小', dataIndex: 'size', align: 'right', render: (size: number) => `${size.toLocaleString()} B` },
            { title: '就绪时间', dataIndex: 'ready_at', render: (value: string | null) => value ? formatDateTime(value) : '—' },
            { title: '状态', render: (_, row) => <><div>{statusLabels[row.status] ?? row.status}</div><CleanupError code={row.error_code} /></> },
            { title: '操作', render: (_, row) => <Button danger type="link" aria-label={`清理 ${row.original_name}`} disabled={loading || busy || row.status !== 'CANDIDATE'} onClick={() => setSelected(row)}>清理</Button> },
          ]} />}
      </Space>
    </Card>
    <Modal title="确认清理文件" open={Boolean(selected)} onCancel={() => { if (!busy) setSelected(undefined); }}
      onOk={() => void confirm()} okText="确认删除" cancelText="取消" confirmLoading={busy} closable={!busy}
      cancelButtonProps={{ disabled: busy }} okButtonProps={{ danger: true, disabled: loading }}>
      <Typography.Paragraph style={{ overflowWrap: 'anywhere' }}>删除文件“{selected?.original_name}”（#{selected?.file_id}，项目 #{selected?.project_id}）？</Typography.Paragraph>
      <Typography.Paragraph>确认后将请求后台永久删除该文件，文件将无法继续绑定到业务。提交时会再次校验本人权限和业务引用。</Typography.Paragraph>
    </Modal>
  </ObjectDetailPage>;
}
