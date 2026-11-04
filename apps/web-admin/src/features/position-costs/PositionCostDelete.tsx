import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Modal } from 'antd';
import { ApiError, type Schema } from '../projects/api';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { positionCostApi } from './api';
import { deletionCommand } from './batch';
import { PositionCostImpactPreview } from './PositionCostImpactPreview';
import { errorLabel, statusLabel } from './labels';

export function PositionCostDelete({ command, onClose, onSaved, onDenied }: {
  command: Schema['PositionCostEnvelopeCommand'];
  onClose: () => void;
  onSaved: () => void;
  onDenied: (error: Error) => void;
}) {
  const [currentCommand, setCurrentCommand] = useState(command);
  const [needsVersionRefresh, setNeedsVersionRefresh] = useState(false);
  const [status, setStatus] = useState<string>();
  const [preview, setPreview] = useState<Schema['PositionCostBatchPreviewOut']>();
  const [key, setKey] = useState<string>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const active = useRef(true);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
      request.current?.abort();
    };
  }, []);

  const fail = (cause: unknown) => {
    if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
      onDenied(cause);
    } else if (cause instanceof ApiError && cause.status === 409) {
      setPreview(undefined);
      setKey(undefined);
      setNeedsVersionRefresh(true);
      setError('数据已变更，请重新预览。');
    } else {
      setError(cause instanceof Error ? cause.message : '请求未完成，请重试。');
    }
  };

  const run = async (apply: boolean) => {
    if (lock.current || (apply && (!preview || !key))) return;
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      if (apply && preview && key) {
        const result = await positionCostApi.apply({
          commands: [currentCommand], preview_digest: preview.digest, idempotency_key: key,
        });
        if (!active.current) return;
        const failed = result.groups.find(group => group.status === 'FAILED');
        if (failed) {
          setError(errorLabel(failed.error));
        } else {
          setStatus(result.groups[0]?.recalculation_status ?? '待查询');
          setPreview(undefined);
          setKey(undefined);
          onSaved();
        }
      } else {
        let nextCommand = currentCommand;
        if (needsVersionRefresh) {
          const controller = new AbortController();
          request.current = controller;
          const page = await positionCostApi.list({
            mode: 'history', month: command.month, position_id: command.position_id,
            search: '', offset: 0, limit: 100,
          }, controller.signal);
          if (!active.current || controller.signal.aborted) return;
          const row = page.items.find(item => item.position_id === command.position_id && item.effective_month === command.month && !item.is_carried);
          const refreshed = row && deletionCommand(row, command.month);
          if (!refreshed) {
            setError('选中月份的已存版本不存在，请关闭并刷新列表。');
            return;
          }
          nextCommand = refreshed;
          setCurrentCommand(refreshed);
        }
        const result = await positionCostApi.preview({ commands: [nextCommand] });
        if (!active.current) return;
        setPreview(result);
        setNeedsVersionRefresh(false);
        setKey(createIdempotencyKey());
      }
    } catch (cause) {
      if (active.current) fail(cause);
    } finally {
      lock.current = false;
      if (active.current) setBusy(false);
    }
  };

  return <Modal open title="删除选中月份标准" onCancel={onClose} closable={!busy}
    keyboard={!busy} mask={{ closable: !busy }} footer={null} destroyOnHidden>
    <p>删除 {command.month} 的已存版本，生效范围以预览为准。</p>
    {error && <Alert type="error" title={error} />}
    {status && <Alert type="info" title={`已保存，${statusLabel(status)}`} />}
    {preview && <PositionCostImpactPreview preview={preview} />}
    <Button disabled={busy || Boolean(status)} onClick={() => void run(false)}>预览影响</Button>{' '}
    <Button type="primary" disabled={busy || !preview || preview.groups.every(group => Boolean(group.error))}
      onClick={() => void run(true)}>确认删除</Button>
  </Modal>;
}
