import { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Card, Checkbox, Collapse, Descriptions, Input, Space, Tag, Typography } from 'antd';
import { ObjectDetailPage, PageState } from '@mmos/ui';
import { erpApi } from '../../shared/api/client';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { spaLinkProps } from '../../shared/navigation/spaLink';
import {
  cliErrorMessage,
  cliFailure,
  groupScopeDetails,
  resolveScopeDetails,
  scopeRiskTag,
  type DeviceInfo,
} from './presentation';

interface Props { user: { display_name: string; employee_no: string }; requestId: string; navigate?: (path: string) => void }
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function CliAuthorizePage(props: Props) {
  return <CliAuthorizePageContent key={props.requestId} {...props} />;
}

function CliAuthorizePageContent({ user, requestId, navigate }: Props) {
  const validId = uuid.test(requestId);
  const [device, setDevice] = useState<DeviceInfo>();
  const [scopes, setScopes] = useState<string[]>([]);
  const [search, setSearch] = useState('');
  const [checked, setChecked] = useState(false);
  const [confirmHighRisk, setConfirmHighRisk] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const [now, setNow] = useState(Date.now);

  useEffect(() => {
    if (!validId) return;
    const controller = new AbortController();
    void erpApi.GET('/api/v1/iam/cli/device-requests/{device_id}/consent', {
      params: { path: { device_id: requestId } }, signal: controller.signal,
    }).then(({ data, error: failure, response }) => {
      if (controller.signal.aborted) return;
      if (!response.ok || !data?.ok || !data.data) throw new Error(cliFailure(failure ?? data));
      setDevice(data.data); setScopes(data.data.scopes); setError(''); setChecked(false); setConfirmHighRisk(true); setSearch('');
    }).catch(cause => {
      if (!controller.signal.aborted) {
        const message = cliErrorMessage(cause);
        setError(message ? `无法读取授权请求：${message}` : '无法读取授权请求，请检查登录状态后重试。');
      }
    });
    return () => controller.abort();
  }, [requestId, validId, retry]);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const expired = device && (!Number.isFinite(Date.parse(device.expires_at)) || Date.parse(device.expires_at) <= now);
  const pending = device?.status === 'PENDING' && !expired;

  const { details, unknownScopes } = useMemo(
    () => (device ? resolveScopeDetails(device.scopes, device.scope_details) : { details: [], unknownScopes: [] }),
    [device],
  );
  const knownScopes = device ? unknownScopes.length === 0 : false;
  const hasWriteScope = details.some(item => item.risk !== 'read') || (device?.scopes.some(scope => !scope.endsWith(':read')) ?? false);
  const hasSessionScope = details.some(item => item.confirmation_mode === 'session');

  const filteredDetails = useMemo(() => {
    const keyword = search.trim().toLowerCase();
    if (!keyword) return details;
    return details.filter(item =>
      item.label.toLowerCase().includes(keyword) ||
      item.scope.toLowerCase().includes(keyword) ||
      item.group_label.toLowerCase().includes(keyword),
    );
  }, [details, search]);

  const groups = useMemo(() => groupScopeDetails(filteredDetails), [filteredDetails]);
  const selectedSet = useMemo(() => new Set(scopes), [scopes]);
  const selectedHasSessionScope = useMemo(
    () => details.some(item => selectedSet.has(item.scope) && item.confirmation_mode === 'session'),
    [details, selectedSet],
  );

  function toggleScope(scope: string, nextChecked: boolean) {
    setScopes(current => {
      if (nextChecked) {
        if (current.includes(scope)) return current;
        const order = new Map((device?.scopes ?? []).map((item, idx) => [item, idx]));
        return [...current, scope].sort((a, b) => (order.get(a) ?? 0) - (order.get(b) ?? 0));
      }
      return current.filter(item => item !== scope);
    });
  }

  function toggleGroup(groupScopes: string[], selectAll: boolean) {
    setScopes(current => {
      const next = new Set(current);
      for (const scope of groupScopes) {
        if (selectAll) next.add(scope);
        else next.delete(scope);
      }
      return (device?.scopes ?? []).filter(scope => next.has(scope));
    });
  }

  async function decide(approved: boolean) {
    if (busy || !pending) return;
    setBusy(true); setError('');
    try {
      const { data, error: failure, response } = await erpApi.POST('/api/v1/iam/cli/device-requests/{device_id}/consent', {
        params: { path: { device_id: requestId } },
        body: approved
          ? {
              approved: true,
              scopes,
              confirm_high_risk: selectedHasSessionScope ? confirmHighRisk : false,
            }
          : { approved: false, scopes: [], confirm_high_risk: false },
      });
      if (!response.ok || !data?.ok || !data.data) throw new Error(cliFailure(failure ?? data));
      setDevice(data.data);
    } catch (cause) { setError(`操作失败：${cliErrorMessage(cause)}。请刷新核实请求状态。`); }
    finally { setBusy(false); }
  }

  return <ObjectDetailPage
    title="CLI 设备授权"
    description="核对终端申请的操作能力，并通过你的员工身份委托访问 MMOS。"
    actions={<Button {...spaLinkProps('/cli/devices', navigate)}>管理我的 CLI 委托</Button>}
  >
    <Card>
      <Space orientation="vertical" size={20} style={{ width: '100%' }}>
        {!validId ? <Alert type="error" title="授权链接无效，请从终端重新发起登录。" /> : <>
          {error && <Alert type="error" title={error} action={<Button onClick={() => setRetry(value => value + 1)} disabled={busy}>重新读取</Button>} />}
          {!device && !error && <PageState state="loading" />}
          {device && <>
            <Descriptions column={1} bordered items={[
              { key: 'employee', label: '授权员工', children: `${user.display_name}（${user.employee_no}）` },
              { key: 'instance', label: 'MMOS 实例', children: device.instance_id },
              { key: 'device', label: '终端名称（申请方提供）', children: device.device_name },
              { key: 'code', label: '核对终端确认码', children: <Typography.Text code strong>{device.verification_code}</Typography.Text> },
              { key: 'expires', label: '请求截止时间', children: formatDateTime(device.expires_at) },
            ]} />
            <Alert type="info" title="授权范围：你当前可见的全部对象" description="所选操作始终受你的实时业务权限限制；对象权限变化时同步生效，不按单个项目隔离。委托最长 8 小时，到期需重新授权。" />
            {hasWriteScope && <Alert type="warning" title="写入授权可创建、修改或提交业务数据，请逐项核对所选能力。" />}
            {hasSessionScope && <Alert type="warning" title="包含高危敏感操作权限" description="在本页确认授权一次后，该终端在委托有效期内执行所选高危写操作将自动通过计划确认，无需逐次打开网页计划确认页；随时可在「我的 CLI 委托」撤销。" />}
            {pending ? <>
              {!knownScopes && <Alert type="error" title="请求包含当前页面不支持的权限，请拒绝并升级客户端。" />}
              {details.length >= 6 && (
                <Input.Search
                  allowClear
                  value={search}
                  onChange={event => setSearch(event.target.value)}
                  placeholder="按业务域、中文名称或权限标识筛选"
                  aria-label="筛选申请权限"
                />
              )}
              <Collapse
                key={groups.map(group => group.group).join(',')}
                defaultActiveKey={groups.map(group => group.group)}
                items={groups.map(bucket => {
                  const groupScopeKeys = bucket.items.map(item => item.scope);
                  const selectedInGroup = groupScopeKeys.filter(scope => selectedSet.has(scope)).length;
                  const allSelected = selectedInGroup === groupScopeKeys.length;
                  const hasGroupSession = bucket.items.some(item => item.confirmation_mode === 'session');
                  const hasGroupWrite = bucket.items.some(item => item.risk !== 'read');
                  return {
                    key: bucket.group,
                    label: (
                      <Space wrap size={8}>
                        <Typography.Text strong>{bucket.group_label}</Typography.Text>
                        <Typography.Text type="secondary">已选 {selectedInGroup}/{groupScopeKeys.length}</Typography.Text>
                        {hasGroupSession ? <Tag color="red">含高危确认项</Tag> : hasGroupWrite ? <Tag color="orange">含写入</Tag> : <Tag color="blue">仅只读</Tag>}
                      </Space>
                    ),
                    extra: (
                      <Button
                        size="small"
                        type="link"
                        disabled={busy}
                        onClick={event => {
                          event.stopPropagation();
                          toggleGroup(groupScopeKeys, !allSelected);
                        }}
                      >
                        {allSelected ? '取消本组' : '全选本组'}
                      </Button>
                    ),
                    children: (
                      <Space orientation="vertical" size={8} style={{ width: '100%' }}>
                        {bucket.items.map(item => {
                          const riskTag = scopeRiskTag(item);
                          return (
                            <div
                              key={item.scope}
                              style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}
                            >
                              <Checkbox
                                checked={selectedSet.has(item.scope)}
                                disabled={busy}
                                onChange={event => toggleScope(item.scope, event.target.checked)}
                              >
                                {item.label}
                              </Checkbox>
                              <Space size={4} wrap>
                                <Tag color={riskTag.color}>{riskTag.text}</Tag>
                                <Typography.Text type="secondary" code style={{ overflowWrap: 'anywhere', wordBreak: 'break-word' }}>
                                  {item.scope}
                                </Typography.Text>
                              </Space>
                            </div>
                          );
                        })}
                      </Space>
                    ),
                  };
                })}
              />
              <Checkbox checked={checked} onChange={event => setChecked(event.target.checked)} disabled={busy}>我已核对终端中的确认码一致</Checkbox>
              {selectedHasSessionScope && (
                <Checkbox
                  checked={confirmHighRisk}
                  onChange={event => setConfirmHighRisk(event.target.checked)}
                  disabled={busy}
                >
                  允许本终端在本次委托有效期内执行所选高危写操作免逐次网页计划确认（撤销委托即失效）
                </Checkbox>
              )}
              <Space wrap>
                <Button type="primary" disabled={!checked || scopes.length === 0 || !knownScopes} loading={busy} onClick={() => void decide(true)}>允许授权</Button>
                <Button disabled={busy} onClick={() => void decide(false)}>拒绝</Button>
              </Space>
            </> : <Alert type={device.status === 'APPROVED' || device.status === 'CLAIMED' ? 'success' : 'info'}
              title={device.status === 'APPROVED' || device.status === 'CLAIMED' ? '已授权，请返回终端继续。' : device.status === 'DENIED' ? '已拒绝此授权请求。' : expired || device.status === 'EXPIRED' ? '请求已过期，请在终端重新登录。' : '此请求已结束，请返回终端核实。'} />}
          </>}
        </>}
      </Space>
    </Card>
  </ObjectDetailPage>;
}
