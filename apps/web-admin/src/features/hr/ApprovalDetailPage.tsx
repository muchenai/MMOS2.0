import { useCallback, useEffect, useMemo, useState } from 'react';
import { ObjectDetailPage } from '@mmos/ui';
import { Alert, App, Button, Descriptions, Modal, Space, Table, Typography } from 'antd';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
import { saveBlob } from '../../shared/api/request';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { canOperate } from '../projects/permissions';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { formatDate, formatDateTime } from '../../shared/presentation/dateTime';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { hrApi } from './api';
import { formDetailRows } from './approvalFormDetail';
import { formatApprovalEmployeeNo, formatApprovalPersonName, unmatchedReasonText } from './approvalUnmatched';
import { canReadChanges } from './permissions';
import {
  approvalCategoryPath,
  approvalDetailTitle,
  clearActiveApprovalDetailContext,
  clearApprovalReturnPath,
  hasApprovalCategoryPage,
  HR_APPROVAL_ROOT,
  lastApprovalReturnPath,
  rememberApprovalReturnPath,
  setActiveApprovalDetailContext,
} from './approvalSections';
import { useReturnOrigin } from '../../shared/navigation/pilotNavigation';

const metadataErrorLabels: Record<string, string> = {
  approval_detail_invalid: '飞书审批详情格式异常，暂无法解析展示信息',
  approval_read_unavailable: '飞书审批服务暂不可用，请稍后重试',
  approval_read_rejected: '飞书审批读取权限或请求被拒绝',
  approval_read_not_configured: '尚未配置飞书审批读取应用',
  approval_display_invalid: '审批展示资料字段校验未通过',
  approval_display_stale: '审批展示资料已过期，请刷新重读',
  approval_subject_unmatched: '飞书身份与人员主库关联待核对',
  approval_subject_missing: '来源业务人员身份待核对',
  approval_subject_ambiguous: '来源包含多名业务人员，归属待核对',
};

const transportLabels: Record<string, string> = {
  HTTP_SIGNED: '飞书实时推送',
  SDK_WEBSOCKET: '系统定时同步',
  POLL_RECOVERY: '定时补拉',
  HISTORY_BACKFILL: '历史补读',
  MANUAL_SYNC: '手动同步',
  API_POLL: '主动同步',
  API_CONFIRMED: '官方接口复核',
};

const LIFECYCLE_APPROVAL_TYPES = new Set([
  'POSITION_TRANSFER',
  'PROBATION_CONVERSION',
  'RESIGNATION',
  'PERSONAL_INFO_CHANGE',
]);

const EFFECTIVE_DATE_LABELS: Partial<Record<string, string>> = {
  POSITION_TRANSFER: '调岗生效时间',
  PROBATION_CONVERSION: '转正生效时间',
  RESIGNATION: '离职生效时间',
  SALARY_ADJUSTMENT: '调薪生效时间',
};

const EFFECTIVE_DATE_ONLY_TYPES = new Set([
  'RESIGNATION',
  'PROBATION_CONVERSION',
  'POSITION_TRANSFER',
  'SALARY_ADJUSTMENT',
]);

const NARRATIVE_FORM_KEYS = new Set([
  'summary',
  'values_statement',
  'career_plan',
  'reason',
  'hr_note',
  'hr_salary_note',
]);

function formatEffectiveDetail(row: Schema['ApprovalDisplayDetail']): string {
  const raw =
    row.effective_at ??
    row.form_detail?.effective_date ??
    row.form_detail?.conversion_date ??
    row.form_detail?.last_workday ??
    null;
  if (!raw) return '—';
  const dt = formatDateTime(raw);
  if (EFFECTIVE_DATE_ONLY_TYPES.has(row.approval_type) || dt.endsWith(' 00:00')) {
    return formatDate(raw);
  }
  return dt;
}

type CollapsedTimelineEvent = Schema['ApprovalDisplayEvent'] & {
  aggregatedCount: number;
  latestCheckedAt: string | null;
};

const SYNC_DEDUP_TRANSPORTS = new Set([
  'HTTP_SIGNED',
  'SDK_WEBSOCKET',
  'MANUAL_SYNC',
  'API_POLL',
  'POLL_RECOVERY',
  'HISTORY_BACKFILL',
]);

const TRANSPORT_PRIORITY: Record<string, number> = {
  HTTP_SIGNED: 6,
  SDK_WEBSOCKET: 5,
  MANUAL_SYNC: 4,
  API_POLL: 3,
  POLL_RECOVERY: 2,
  HISTORY_BACKFILL: 1,
};

function isDuplicateSyncEvent(prev: CollapsedTimelineEvent, item: Schema['ApprovalDisplayEvent']): boolean {
  if (prev.feishu_status !== item.feishu_status || prev.erp_status !== item.erp_status) return false;
  if (!SYNC_DEDUP_TRANSPORTS.has(prev.transport) || !SYNC_DEDUP_TRANSPORTS.has(item.transport)) return false;
  if (!prev.occurred_at || !item.occurred_at) return false;
  const prevMs = Date.parse(prev.occurred_at);
  const itemMs = Date.parse(item.occurred_at);
  if (!Number.isFinite(prevMs) || !Number.isFinite(itemMs) || Math.abs(itemMs - prevMs) > 2000) {
    return false;
  }
  if (prev.event_version != null && item.event_version != null && prev.event_version !== item.event_version) {
    const isMsPair = prev.event_version >= 1e12 && item.event_version >= 1e12;
    if (!(isMsPair && Math.abs(item.event_version - prev.event_version) <= 2000)) {
      if (prev.transport === item.transport) return false;
    }
  }
  return true;
}

function collapseTimeline(events: Schema['ApprovalDisplayEvent'][]): CollapsedTimelineEvent[] {
  const result: CollapsedTimelineEvent[] = [];
  for (const item of events) {
    const itemCount = Math.max(1, item.check_count ?? 1);
    const itemCheckedAt = item.last_checked_at ?? item.received_at ?? item.occurred_at ?? null;
    const prev = result[result.length - 1];
    if (
      prev &&
      item.transport === 'API_CONFIRMED' &&
      prev.transport === 'API_CONFIRMED' &&
      prev.feishu_status === item.feishu_status &&
      prev.erp_status === item.erp_status
    ) {
      prev.aggregatedCount += itemCount;
      prev.latestCheckedAt = itemCheckedAt ?? prev.latestCheckedAt;
      prev.occurred_at = item.occurred_at ?? prev.occurred_at;
      prev.received_at = item.received_at;
      continue;
    }
    if (prev && isDuplicateSyncEvent(prev, item)) {
      prev.aggregatedCount += itemCount;
      if ((TRANSPORT_PRIORITY[item.transport] ?? 0) > (TRANSPORT_PRIORITY[prev.transport] ?? 0)) {
        prev.transport = item.transport;
      }
      prev.latestCheckedAt = itemCheckedAt ?? prev.latestCheckedAt;
      prev.received_at = item.received_at;
      continue;
    }
    result.push({
      ...item,
      aggregatedCount: itemCount,
      latestCheckedAt: itemCheckedAt,
    });
  }
  return result;
}

function RetryExecution({ instanceCode, reload, deny }: { instanceCode: string; reload: () => void; deny: (error: Error) => void }) {
  const { message } = App.useApp();
  const mutation = useMutation(deny);
  return <Space vertical>
    <Button loading={mutation.pending} onClick={() => void mutation.run(() => hrApi.retryExecution(instanceCode, createIdempotencyKey()), () => { void message.success?.('已重新提交审批核验'); reload(); })}>重新核验</Button>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
  </Space>;
}

function ExecutionDifference({ row }: { row: Schema['ApprovalDisplayDetail'] }) {
  const fields = [
    { key: 'department_name', label: '部门' }, { key: 'position_name', label: '职位' },
    { key: 'employment_status', label: '在职状态' }, { key: 'probation_status', label: '试用阶段' },
  ] as const;
  if (!row.execution_before && !row.execution_after) return null;
  const display = (value: string | null | undefined, key: typeof fields[number]['key']) => value == null ? '未提供' : key === 'employment_status' ? <EnumTag domain="employment" value={value} /> : key === 'probation_status' ? <EnumTag domain="probation" value={value} /> : value;
  return <><Typography.Title level={2}>执行前后内容</Typography.Title><Table rowKey="key" pagination={false} scroll={{ x: 600 }} dataSource={fields.map(field => ({ ...field, before: row.execution_before?.[field.key], after: row.execution_after?.[field.key] }))} columns={[
    { title: '字段', dataIndex: 'label' }, { title: '执行前', render: (_, item) => display(item.before, item.key) }, { title: '执行后', render: (_, item) => display(item.after, item.key) },
  ]} /></>;
}

type EvidencePreviewState = {
  name: string;
  url: string;
  blob: Blob;
  kind: 'pdf' | 'image';
};

export function ApprovalDetailPage({ instanceCode, capabilities, navigate }: { instanceCode: string; capabilities: Capabilities; navigate: (path: string) => void }) {
  const { message } = App.useApp();
  const [attachmentLoadingKey, setAttachmentLoadingKey] = useState<string | null>(null);
  const [evidencePreview, setEvidencePreview] = useState<EvidencePreviewState | null>(null);
  useEffect(() => {
    if (!evidencePreview) return;
    return () => URL.revokeObjectURL(evidencePreview.url);
  }, [evidencePreview]);
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.approval(instanceCode, signal), [instanceCode]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const rematch = useMutation(state.deny);
  const openEvidenceAttachment = useCallback(
    async (code: string, att: { index: number; name: string }, preview: boolean) => {
      const actionKey = `${att.index}:${preview ? 'preview' : 'download'}`;
      if (attachmentLoadingKey) return;
      setAttachmentLoadingKey(actionKey);
      try {
        const { blob, headers, filename } = await hrApi.approvalAttachmentBlob(code, att.index, preview);
        const resolvedName = filename || att.name;
        const disposition = headers.get('content-disposition') ?? '';
        const contentType = (headers.get('content-type') || blob.type || '').toLowerCase();
        const isImage = contentType.startsWith('image/');
        const isPdf = contentType.includes('application/pdf');
        const canOpenInline = preview && disposition.toLowerCase().includes('inline') && (isPdf || isImage);
        if (canOpenInline) {
          const objectUrl = URL.createObjectURL(blob);
          setEvidencePreview({
            name: resolvedName,
            url: objectUrl,
            blob,
            kind: isImage ? 'image' : 'pdf',
          });
        } else {
          saveBlob(blob, resolvedName);
        }
      } catch (err) {
        const errText =
          err instanceof ApiError && err.message
            ? err.message
            : preview
              ? '证明材料预览失败，请稍后重试'
              : '证明材料下载失败，请稍后重试';
        void message.error?.(errText);
      } finally {
        setAttachmentLoadingKey(null);
      }
    },
    [attachmentLoadingKey, message],
  );
  const row = state.data;
  useEffect(() => {
    if (!row) {
      clearActiveApprovalDetailContext(instanceCode);
      return;
    }
    setActiveApprovalDetailContext(instanceCode, row.approval_type);
    if (hasApprovalCategoryPage(row.approval_type)) {
      rememberApprovalReturnPath(approvalCategoryPath(row.approval_type));
    } else {
      clearApprovalReturnPath();
    }
  }, [instanceCode, row]);
  useEffect(() => () => clearActiveApprovalDetailContext(instanceCode), [instanceCode]);
  const isLifecycle = row ? LIFECYCLE_APPROVAL_TYPES.has(row.approval_type) : false;
  const isAttendanceReadOnly = row ? row.approval_type === 'LEAVE' || row.approval_type === 'OVERTIME' : false;
  const isTransfer = row?.approval_type === 'POSITION_TRANSFER';
  const timelineRows = useMemo(() => collapseTimeline(row?.timeline ?? []), [row?.timeline]);
  const effectiveLabel = row ? EFFECTIVE_DATE_LABELS[row.approval_type] : undefined;
  const returnTarget = row
    ? (hasApprovalCategoryPage(row.approval_type) ? approvalCategoryPath(row.approval_type) : HR_APPROVAL_ROOT)
    : (lastApprovalReturnPath() ?? HR_APPROVAL_ROOT);
  const encodedOrigin = useReturnOrigin(`hr-approval:${encodeURIComponent(instanceCode)}`);
  const rawOrigin = useReturnOrigin(`hr-approval:${instanceCode}`);
  const origin = encodedOrigin ?? rawOrigin;
  const backTarget =
    origin && /^\/people\/[1-9]\d*$/.test(origin.pathname)
      ? { label: '返回人员详情', path: origin.path }
      : origin && /^\/personnel-changes\/[1-9]\d*$/.test(origin.pathname)
        ? { label: '返回人事异动', path: origin.path }
        : { label: '返回审批列表', path: returnTarget };
  const detailTitle = row ? approvalDetailTitle(row.approval_type) : '人事审批详情';
  return <div className="hr-detail-page" style={{ overflowWrap: 'anywhere' }}><ObjectDetailPage title={detailTitle} back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }}
    actions={row?.can_retry_execution && canOperate(capabilities, 'integration.configure_hr_approvals') ? <RetryExecution key={row.instance_code} instanceCode={row.instance_code} reload={state.reload} deny={state.deny} /> : undefined}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <>
      {row.erp_status === 'OBSERVED' && (
        <p className="ant-typography-secondary">
          {isLifecycle
            ? '仅作记录展示，不自动改档案。'
            : isAttendanceReadOnly
              ? '仅作记录展示，不自动改档案；已关联至该员工「飞书出勤记录」供核对。'
              : '仅作记录展示，不自动改档案。'}
        </p>
      )}
      {row.instance_code.startsWith('LOCAL-TEST-') && <Alert type="info" showIcon title="本地测试数据" description="该记录仅用于本地只读验收，不代表真实飞书审批。" />}
      {row.erp_status === 'PROCESSED' && <p className="ant-typography-secondary">事件已处理；是否生效请查看人事异动结果。</p>}
      {(row.metadata_status !== 'READ' || Boolean(row.metadata_error_code)) && (
        <Alert
          type={row.metadata_status === 'FAILED' || row.metadata_status === 'READ' ? 'warning' : 'info'}
          showIcon
          title={
            row.metadata_status === 'FAILED'
              ? '审批展示资料读取失败'
              : row.metadata_status === 'READ'
                ? '审批人员关联待核对'
                : '审批展示资料待读取'
          }
          description={
            <Space orientation="vertical" size={4} style={{ width: '100%' }}>
              <div>
                {(row.metadata_error_code && metadataErrorLabels[row.metadata_error_code])
                  || (row.metadata_error_code ? '审批展示资料读取异常，请稍后重试。' : '审批编号、人员和生效信息尚未完整读取。')}
              </div>
              {row.metadata_status !== 'READ' && rematch.error && (
                <Alert type="error" showIcon title={rematch.error.message} />
              )}
            </Space>
          }
          action={
            row.metadata_status !== 'READ' ? (
              <Button
                size="small"
                loading={rematch.pending}
                onClick={() =>
                  void rematch.run(
                    () => hrApi.rematchApproval(row.instance_code),
                    (updated) => {
                      if (updated.person_id) {
                        void message.success?.(
                          `已重新读取并匹配人员：${updated.person_name ?? ''}${updated.employee_no ? `（${updated.employee_no}）` : ''}`,
                        );
                      } else if (updated.metadata_status === 'READ') {
                        void message.info?.('已重新读取审批详情，人员关联待核对');
                      } else {
                        void message.warning?.('审批展示资料仍未读取完成，请稍后重试');
                      }
                      state.reload();
                    },
                  )
                }
              >
                重新读取
              </Button>
            ) : undefined
          }
        />
      )}
      {!row.person_id && row.metadata_status === 'READ' && (() => {
        const reason = unmatchedReasonText(row);
        const refParts = [
          row.subject_ref_name ? `姓名：${row.subject_ref_name}` : null,
          row.subject_ref_employee_no ? `飞书工号：${row.subject_ref_employee_no}` : null,
        ].filter(Boolean);
        return (
          <Alert
            type="warning"
            showIcon
            title="审批记录尚未匹配人员"
            description={
              <Space orientation="vertical" size={4} style={{ width: '100%' }}>
                {reason && <div>未匹配原因：{reason}</div>}
                {refParts.length > 0 && (
                  <div>飞书原单参考：{refParts.join(' / ')}（仅作核对参考，未自动绑定人员主库）</div>
                )}
                <div>系统不会按姓名自动绑定人员，请在人事主库或飞书同步中心核对后点击「重新匹配」。</div>
                {rematch.error && <Alert type="error" showIcon title={rematch.error.message} />}
              </Space>
            }
            action={
              <Space wrap>
                <Button
                  size="small"
                  type="primary"
                  loading={rematch.pending}
                  onClick={() =>
                    void rematch.run(
                      () => hrApi.rematchApproval(row.instance_code),
                      (updated) => {
                        if (updated.person_id) {
                          void message.success?.(
                            `已完成人员匹配：${updated.person_name ?? ''}${updated.employee_no ? `（${updated.employee_no}）` : ''}`,
                          );
                        } else {
                          const latestReason = unmatchedReasonText(updated);
                          void message.info?.(
                            latestReason ? `已重读，仍未匹配：${latestReason}` : '已重读，审批记录仍未匹配人员',
                          );
                        }
                        state.reload();
                      },
                    )
                  }
                >
                  重新匹配
                </Button>
                <Button
                  size="small"
                  type="link"
                  onClick={() => {
                    const value = row.employee_no || row.subject_ref_employee_no || row.person_name || row.subject_ref_name;
                    navigate(value ? `/people?search=${encodeURIComponent(value)}` : '/people');
                  }}
                >
                  去人员主库核对
                </Button>
              </Space>
            }
          />
        );
      })()}
      <Descriptions bordered column={{ xs: 1, md: 2 }} items={[
        { key: 'serial', label: '审批编号', children: row.serial_number ?? '待读取' },
        { key: 'type', label: '审批类型', children: <EnumTag domain="hrApprovalType" value={row.approval_type} /> },
        { key: 'employee', label: '工号', children: formatApprovalEmployeeNo(row) },
        { key: 'person', label: '姓名', children: row.person_id ? <Button type="link" style={{ whiteSpace: 'normal', height: 'auto', maxWidth: '100%', overflowWrap: 'anywhere' }} onClick={() => navigate(`/people/${row.person_id}`)}>{row.person_name ?? '未匹配'}</Button> : formatApprovalPersonName(row) },
        { key: 'feishu', label: '飞书审批状态', children: <EnumTag domain="feishuApproval" value={row.feishu_status} /> },
        ...(isLifecycle ? [{ key: 'erp', label: '系统同步状态', children: <EnumTag domain="hrExecution" value={row.erp_status} /> }] : []),
        { key: 'metadata', label: '展示资料', children: <EnumTag domain="approvalMetadata" value={row.metadata_status} /> },
        { key: 'received', label: '接收时间', children: formatDateTime(row.received_at) },
        ...(effectiveLabel ? [{ key: 'effective', label: effectiveLabel, children: formatEffectiveDetail(row) }] : []),
        ...(isLifecycle ? [
          { key: 'execution_start', label: '启用起点', children: formatDateTime(row.execution_started_at) },
          { key: 'applied', label: '实际生效时间', children: formatDateTime(row.applied_at) },
        ] : []),
        ...(isTransfer ? [
          { key: 'department', label: '目标部门', children: row.target.department_name ?? '未匹配' },
          { key: 'position', label: '目标职位', children: row.target.position_name ?? '未匹配' },
        ] : []),
      ]} />
      {(row.form_detail || (row.approval_type === 'SALARY_ADJUSTMENT' && (row.evidence_attachments?.length ?? 0) > 0)) && (() => {
        const evidenceList = row.approval_type === 'SALARY_ADJUSTMENT' ? (row.evidence_attachments ?? []) : [];
        const baseRows = row.form_detail ? formDetailRows(row.form_detail) : [];
        const hasAttachmentRow = baseRows.some(item => item.key === 'attachment_count');
        const renderEvidenceChildren = (fallbackText?: string) =>
          evidenceList.length > 0 ? (
            <Space orientation="vertical" size={4} style={{ width: '100%' }}>
              {evidenceList.map(att => {
                const previewKey = `${att.index}:preview`;
                const downloadKey = `${att.index}:download`;
                return (
                  <Space key={att.index} size={8} wrap>
                    <span>{att.name}</span>
                    <Button
                      type="link"
                      size="small"
                      style={{ paddingInline: 0 }}
                      loading={attachmentLoadingKey === previewKey}
                      disabled={Boolean(attachmentLoadingKey) && attachmentLoadingKey !== previewKey}
                      onClick={() => void openEvidenceAttachment(row.instance_code, att, true)}
                    >
                      预览
                    </Button>
                    <Button
                      type="link"
                      size="small"
                      style={{ paddingInline: 0 }}
                      loading={attachmentLoadingKey === downloadKey}
                      disabled={Boolean(attachmentLoadingKey) && attachmentLoadingKey !== downloadKey}
                      onClick={() => void openEvidenceAttachment(row.instance_code, att, false)}
                    >
                      下载
                    </Button>
                  </Space>
                );
              })}
            </Space>
          ) : (
            <Typography.Text type="secondary">
              {fallbackText ?? '0 个'}（暂不支持在线读取，请在飞书客户端查看）
            </Typography.Text>
          );
        const detailItems = [
          ...baseRows.map(item => {
            if (item.key === 'attachment_count' && row.approval_type === 'SALARY_ADJUSTMENT') {
              return {
                key: item.key,
                label: item.label,
                span: { xs: 1, md: 2 },
                children: renderEvidenceChildren(item.value),
              };
            }
            return {
              key: item.key,
              label: item.label,
              span: NARRATIVE_FORM_KEYS.has(item.key) ? { xs: 1, md: 2 } : 1,
              children: NARRATIVE_FORM_KEYS.has(item.key)
                ? <span style={{ whiteSpace: 'pre-wrap' }}>{item.value}</span>
                : item.value,
            };
          }),
          ...(!hasAttachmentRow && evidenceList.length > 0
            ? [{
                key: 'evidence_attachments',
                label: '证明材料',
                span: { xs: 1, md: 2 },
                children: renderEvidenceChildren(),
              }]
            : []),
        ];
        return (
          <>
            <Typography.Title level={2}>申请内容</Typography.Title>
            <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={detailItems} />
          </>
        );
      })()}
      {row.unprocessed_reason && (isLifecycle || row.execution_error || row.metadata_status === 'NOT_READ') && (
        <Alert
          type={row.execution_error || row.metadata_status === 'FAILED' ? 'warning' : 'info'}
          showIcon
          title={row.execution_error || row.metadata_status === 'FAILED' ? '未处理原因' : '处理状态说明'}
          description={row.unprocessed_reason}
        />
      )}
      {row.execution_error && row.execution_error !== row.unprocessed_reason && <Alert type="warning" showIcon title="执行说明" description={row.execution_error} />}
      {isLifecycle && <ExecutionDifference row={row} />}
      {isLifecycle && canReadChanges(capabilities) && <><Typography.Title level={2}>关联人事异动</Typography.Title><Space wrap>{row.personnel_change_ids.length ? row.personnel_change_ids.map((id, idx) => <Button key={id} type="link" onClick={() => navigate(`/personnel-changes/${id}`)}>{row.personnel_change_ids.length > 1 ? `查看关联人事异动（第 ${idx + 1} 条）` : '查看关联人事异动'}</Button>) : '暂无可见人事异动'}</Space></>}
      <Typography.Title level={2}>事件时间线</Typography.Title>
      <Table bordered rowKey="id" dataSource={timelineRows} pagination={false} scroll={{ x: 760 }} columns={[
        { title: '飞书审批状态', dataIndex: 'feishu_status', render: value => <EnumTag domain="feishuApproval" value={value} /> },
        { title: '系统处理状态', dataIndex: 'erp_status', render: value => <EnumTag domain="hrExecution" value={value} /> },
        { title: '事件时间', dataIndex: 'occurred_at', render: formatDateTime },
        { title: '接收时间', dataIndex: 'received_at', render: formatDateTime },
        {
          title: '接收方式',
          dataIndex: 'transport',
          render: (value: string | null, item: CollapsedTimelineEvent) => {
            const label = (value && transportLabels[value]) || value || '—';
            if (value === 'API_CONFIRMED' && item.aggregatedCount > 1) {
              const latestText = item.latestCheckedAt ? formatDateTime(item.latestCheckedAt) : formatDateTime(item.received_at);
              return `${label}（最近复核于 ${latestText}，累计复核 ${item.aggregatedCount} 次）`;
            }
            return label;
          },
        },
      ]} />
    </>}
  </ObjectDetailPage>
    <Modal
      open={Boolean(evidencePreview)}
      centered
      width={920}
      title={evidencePreview ? `证明材料预览 · ${evidencePreview.name}` : '证明材料预览'}
      onCancel={() => setEvidencePreview(null)}
      styles={{ body: { padding: 12, maxHeight: 'calc(100vh - 200px)', overflow: 'auto' } }}
      footer={
        <Space>
          {evidencePreview && (
            <Button type="primary" onClick={() => saveBlob(evidencePreview.blob, evidencePreview.name)}>
              下载文件
            </Button>
          )}
          <Button onClick={() => setEvidencePreview(null)}>关闭</Button>
        </Space>
      }
    >
      {evidencePreview?.kind === 'image' ? (
        <div style={{ textAlign: 'center' }}>
          <img
            src={evidencePreview.url}
            alt={evidencePreview.name}
            style={{ maxWidth: '100%', maxHeight: '72vh', objectFit: 'contain' }}
          />
        </div>
      ) : evidencePreview ? (
        <iframe
          title={evidencePreview.name}
          src={evidencePreview.url}
          style={{ width: '100%', height: '72vh', border: 'none' }}
        />
      ) : null}
    </Modal>
  </div>;
}
