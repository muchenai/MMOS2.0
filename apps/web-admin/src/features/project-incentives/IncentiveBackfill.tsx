import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Form, Input, Space } from 'antd';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { incentiveApi, type IncentiveSource } from './api';
import { incentiveFailure, incentiveTime } from './presentation';

export function IncentiveBackfill({ source, onDenied, open: controlledOpen }: { source: IncentiveSource; onDenied: (error: Error) => void; open?: boolean }) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  const controlled = controlledOpen !== undefined;
  const open = controlled ? controlledOpen : uncontrolledOpen;
  if (controlled) {
    return open ? <BackfillForm source={source} onDenied={onDenied} /> : null;
  }
  return <div className="incentive-backfill-trigger">
    <Button onClick={() => setUncontrolledOpen(value => !value)}>{open ? '收起历史补采' : '历史补采'}</Button>
    {open && <BackfillForm source={source} onDenied={onDenied} />}
  </div>;
}

function BackfillForm({ source, onDenied }: { source: IncentiveSource; onDenied: (error: Error) => void }) {
  const [previewId, setPreviewId] = useState<number>();
  const mutation = useMutation(onDenied);
  const rangeRevision = useRef(0);
  return <section className="incentive-subpanel incentive-backfill" aria-label="历史补采范围">
    <div className="incentive-subpanel-header">
      <h3>历史补采</h3>
    </div>
    <Alert type="info" showIcon title="先预览，再确认补采" description="选择明确时间范围，预览只统计实例。确认后才创建同步任务；目前每次最多 31 天、1000 条实例。" />
    <Form<{ start_at: string; end_at: string }>
      className="incentive-backfill-form"
      layout="vertical"
      disabled={mutation.pending}
      onValuesChange={() => { rangeRevision.current++; setPreviewId(undefined); }}
      onFinish={values => {
        const revision = rangeRevision.current;
        setPreviewId(undefined);
        void mutation.run(() => incentiveApi.previewBackfill(source.id, { start_at: new Date(values.start_at).toISOString(), end_at: new Date(values.end_at).toISOString() }), preview => { if (revision === rangeRevision.current) setPreviewId(preview.id); });
      }}
    >
      <div className="incentive-backfill-row">
        <Form.Item name="start_at" label="开始时间（本地时区）" rules={[{ required: true, message: '请选择开始时间' }]} className="incentive-backfill-field">
          <Input type="datetime-local" />
        </Form.Item>
        <Form.Item name="end_at" label="结束时间（本地时区）" dependencies={['start_at']} rules={[{ required: true, message: '请选择结束时间' }, ({ getFieldValue }) => ({ validator(_, value: string) {
          const start = new Date(String(getFieldValue('start_at'))).getTime();
          const end = new Date(value).getTime();
          if (!value || !Number.isFinite(start) || !Number.isFinite(end)) return Promise.resolve();
          return end > start && end - start <= 31 * 86400000 ? Promise.resolve() : Promise.reject(new Error('结束时间须晚于开始时间，范围不能超过 31 天'));
        } })]} className="incentive-backfill-field">
          <Input type="datetime-local" />
        </Form.Item>
        <div className="incentive-backfill-submit">
          <Button htmlType="submit" loading={mutation.pending}>预览范围</Button>
        </div>
      </div>
    </Form>
    {mutation.error && <Alert type="error" showIcon title={incentiveFailure(mutation.error.message)} />}
    {previewId !== undefined && <BackfillPreview key={previewId} previewId={previewId} source={source} onDenied={onDenied} />}
  </section>;
}

function BackfillPreview({ previewId, source, onDenied }: { previewId: number; source: IncentiveSource; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.backfill(previewId, signal), [previewId]));
  const mutation = useMutation(onDenied);
  const command = useRef<string | undefined>(undefined);
  const [now, setNow] = useState(() => Date.now());
  const expiresAt = state.data?.expires_at;
  useEffect(() => {
    if (!expiresAt) return;
    const delay = Date.parse(expiresAt) - Date.now();
    const timer = window.setTimeout(() => setNow(Date.now()), Math.max(0, Math.min(delay, 2147483647)));
    return () => window.clearTimeout(timer);
  }, [expiresAt]);
  useEffect(() => {
    if (!state.data || !['PENDING', 'PROCESSING'].includes(state.data.state)) return;
    const timer = window.setTimeout(state.reload, 5000);
    return () => window.clearTimeout(timer);
  }, [state.data, state.reload]);
  if (!state.data) return <div className="incentive-backfill-preview"><ResourceState error={state.error} reload={state.reload} /></div>;
  const preview = state.data;
  const labels: Record<string, string> = { PENDING: '正在生成补采预览', PROCESSING: '正在生成补采预览', READY: '补采预览已就绪', FAILED: '补采预览失败', CONFIRMED: '已确认补采，请在同步任务中查看结果' };
  const expired = Date.parse(preview.expires_at) <= now;
  const canConfirm = preview.state === 'READY' && !expired && preview.generation === source.generation && source.enabled && source.live_verified && preview.instance_count > 0;
  return <div className="incentive-backfill-preview">
    <Alert type={preview.state === 'FAILED' ? 'error' : preview.state === 'CONFIRMED' ? 'success' : 'info'} showIcon title={labels[preview.state] ?? '预览状态待核实'} description={preview.warning} />
    <Descriptions
      bordered
      size="small"
      column={{ xs: 1, sm: 2, lg: 4 }}
      items={[
        { key: 'start', label: '预览开始时间', children: incentiveTime(preview.start_at) },
        { key: 'end', label: '预览结束时间', children: incentiveTime(preview.end_at) },
        { key: 'count', label: '范围内实例数量', children: preview.instance_count },
        { key: 'expiry', label: '预览有效期至', children: incentiveTime(preview.expires_at) },
      ]}
    />
    {preview.error_code && <Alert type="error" showIcon title={incentiveFailure(preview.error_code)} />}
    {expired && preview.state !== 'CONFIRMED' && <Alert type="warning" showIcon title="预览已过期，请重新预览范围" />}
    {(!source.enabled || !source.live_verified) && <Alert type="warning" showIcon title="来源须完成真实验证并启用后才可确认补采" />}
    {mutation.error && <Alert type="error" showIcon title={incentiveFailure(mutation.error.message)} />}
    <Space wrap>
      <Button onClick={state.reload} disabled={mutation.pending}>刷新预览</Button>
      {preview.state === 'READY' && <Button type="primary" disabled={!canConfirm} loading={mutation.pending} onClick={() => {
        if (!canConfirm || Date.parse(preview.expires_at) <= Date.now()) return;
        const key = command.current ?? createIdempotencyKey();
        command.current = key;
        void mutation.run(() => incentiveApi.confirmBackfill(preview.id, key), state.reload);
      }}>确认补采 {preview.instance_count} 条实例</Button>}
    </Space>
  </div>;
}
