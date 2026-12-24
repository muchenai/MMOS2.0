import { useEffect, useState } from 'react';
import { Alert, Button, Card, Popconfirm, Space, Table, Tag, Typography } from 'antd';
import { ObjectDetailPage } from '@mmos/ui';
import { erpApi } from '../../shared/api/client';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { spaLinkProps } from '../../shared/navigation/spaLink';
import { cliErrorMessage, cliFailure, resolveGrantScopeLabels, type GrantInfo } from './presentation';

const DEFAULT_VISIBLE_SCOPES = 5;

const nowrapCell = (minWidth: number) => () => ({
  style: { whiteSpace: 'nowrap' as const, minWidth },
});

function GrantScopesCell({
  scopes,
  scopeDetails,
}: {
  scopes: string[];
  scopeDetails?: GrantInfo['scope_details'];
}) {
  const [expanded, setExpanded] = useState(false);
  const labels = resolveGrantScopeLabels(scopes, scopeDetails);
  if (labels.length === 0) return <span>—</span>;
  if (labels.length <= DEFAULT_VISIBLE_SCOPES) {
    return (
      <span style={{ wordBreak: 'break-word', overflowWrap: 'anywhere' }}>
        {labels.join('、')}
      </span>
    );
  }
  const hiddenCount = labels.length - DEFAULT_VISIBLE_SCOPES;
  return (
    <div style={{ minWidth: 0 }}>
      {expanded ? (
        <>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            共 {labels.length} 项权限
          </Typography.Text>
          <div
            style={{
              maxHeight: 200,
              overflowY: 'auto',
              marginTop: 4,
              padding: '6px 8px',
              borderRadius: 6,
              background: 'var(--mmos-subtle, #f5f5f5)',
              border: '1px solid var(--mmos-divider, #e5e7eb)',
              wordBreak: 'break-word',
              overflowWrap: 'anywhere',
            }}
          >
            {labels.join('、')}
          </div>
        </>
      ) : (
        <div style={{ wordBreak: 'break-word', overflowWrap: 'anywhere' }}>
          {labels.slice(0, DEFAULT_VISIBLE_SCOPES).join('、')}
          <Typography.Text type="secondary"> 等共 {labels.length} 项</Typography.Text>
        </div>
      )}
      <Button
        type="link"
        size="small"
        aria-expanded={expanded}
        style={{ paddingInline: 0, height: 'auto', marginTop: 2 }}
        onClick={() => setExpanded(value => !value)}
      >
        {expanded ? '收起' : `展开全部（+${hiddenCount} 项）`}
      </Button>
    </div>
  );
}

export function CliDevicesPage({ navigate }: { navigate?: (path: string) => void } = {}) {
  const [items, setItems] = useState<GrantInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    void erpApi.GET('/api/v1/iam/cli/grants', { signal: controller.signal }).then(({ data, response }) => {
      if (controller.signal.aborted) return;
      if (!response.ok || !data?.ok || !data.data) throw new Error('load');
      setItems(data.data.items); setError('');
    }).catch(() => { if (!controller.signal.aborted) setError('无法读取 CLI 委托，请重试。'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [retry]);
  async function revoke(id?: string) {
    if (loading || busy) return;
    setBusy(true); setError('');
    try {
      const result = id
        ? await erpApi.POST('/api/v1/iam/cli/grants/{grant_id}/revoke', { params: { path: { grant_id: id } } })
        : await erpApi.POST('/api/v1/iam/cli/grants/revoke-all');
      if (!result.response.ok || !result.data?.ok || !result.data.data?.revoked) throw new Error(cliFailure(result.error ?? result.data));
      setItems(rows => rows.map(row => !id || row.id === id ? { ...row, revoked_at: new Date().toISOString() } : row));
    } catch (cause) { setError(`撤销失败：${cliErrorMessage(cause)}。请重试或刷新核实。`); }
    finally { setBusy(false); }
  }
  const active = (row: GrantInfo) => !row.revoked_at && Date.parse(row.expires_at) > now;
  return <ObjectDetailPage
    title="我的 CLI 委托"
    description="撤销后终端立即失去访问权限，不影响浏览器登录。"
    back={navigate ? { label: '返回我的账号', onClick: () => navigate('/account') } : undefined}
    actions={<Button {...spaLinkProps('/account', navigate)}>返回我的账号</Button>}
  >
    <Card style={{ marginBottom: 24 }} styles={{ body: { padding: '16px 20px 24px' } }}>
      <Space orientation="vertical" size={16} style={{ width: '100%', minWidth: 0 }}>
        <Space wrap>
          <Button disabled={loading || busy} onClick={() => { if (loading || busy) return; setLoading(true); setRetry(value => value + 1); }}>刷新</Button>
          <Popconfirm title="撤销所有 CLI 委托？" description="所有终端需要重新登录授权。" onConfirm={() => revoke()} okButtonProps={{ disabled: loading || busy }} okText="撤销全部" cancelText="取消">
            <Button danger disabled={loading || busy || !items.some(active)}>撤销全部</Button>
          </Popconfirm>
        </Space>
        {error && <Alert type="error" title={error} />}
        <div style={{ width: '100%', minWidth: 0 }}>
          <Table<GrantInfo> size="small" rowKey="id" dataSource={items} loading={loading} scroll={{ x: 920 }} pagination={{ pageSize: 10, style: { marginBottom: 0 } }}
            locale={{ emptyText: '暂无 CLI 委托，请从终端发起登录。' }} columns={[
              {
                title: '终端',
                dataIndex: 'device_name',
                width: 230,
                onHeaderCell: nowrapCell(200),
                onCell: () => ({ style: { minWidth: 200, wordBreak: 'break-word' } }),
              },
              {
                title: '允许操作',
                dataIndex: 'scopes',
                onHeaderCell: nowrapCell(100),
                onCell: () => ({ style: { minWidth: 260, whiteSpace: 'normal', wordBreak: 'break-word' } }),
                render: (scopes: string[], row: GrantInfo) => (
                  <Space orientation="vertical" size={4} style={{ width: '100%' }}>
                    {row.high_risk_confirmed_at && (
                      <Tag color="gold" style={{ width: 'fit-content' }} title={`高危预确认时间：${formatDateTime(row.high_risk_confirmed_at)}`}>
                        高危写操作已预确认（免逐次计划确认）
                      </Tag>
                    )}
                    <GrantScopesCell scopes={scopes} scopeDetails={row.scope_details} />
                  </Space>
                ),
              },
              {
                title: '到期时间',
                dataIndex: 'expires_at',
                width: 176,
                onHeaderCell: nowrapCell(168),
                onCell: nowrapCell(168),
                render: (value: string) => formatDateTime(value),
              },
              {
                title: '状态',
                width: 96,
                onHeaderCell: nowrapCell(88),
                onCell: nowrapCell(88),
                render: (_, row) => row.revoked_at ? '已撤销' : active(row) ? '有效' : '已过期',
              },
              {
                title: '操作',
                width: 96,
                onHeaderCell: nowrapCell(88),
                onCell: nowrapCell(88),
                render: (_, row) => (
                  <Popconfirm
                    title={`撤销终端「${row.device_name}」的 CLI 委托？`}
                    description="撤销后该终端立即失去访问权限，需要重新登录授权。"
                    onConfirm={() => revoke(row.id)}
                    okButtonProps={{ danger: true, disabled: loading || busy }}
                    okText="确认撤销"
                    cancelText="取消"
                    disabled={loading || busy || !active(row)}
                  >
                    <Button danger type="link" aria-label={`撤销 ${row.device_name}`} disabled={loading || busy || !active(row)}>撤销</Button>
                  </Popconfirm>
                ),
              },
            ]} />
        </div>
      </Space>
    </Card>
  </ObjectDetailPage>;
}
