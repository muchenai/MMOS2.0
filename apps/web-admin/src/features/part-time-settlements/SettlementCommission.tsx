import { useState, type ComponentProps } from 'react';
import { Alert, Button, Modal, Select, Space, Table } from 'antd';
import { canOpenOriginal } from '../../shared/finance/fieldAccess';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { useMutation } from '../projects/useResource';
import { canRevealIdentity } from './access';
import { settlementApi, type SettlementDetail } from './api';
import { PartTimeSettlementPeople } from './PartTimeSettlementPeople';
import { ProtectedValue } from './ProtectedValue';
import { attachmentLabel, attachmentStates, processingStateLabel } from './presentation';

type Attachment = SettlementDetail['attachments'][number];
type Processing = SettlementDetail['processing'][number];
type CommissionProps = Pick<ComponentProps<typeof PartTimeSettlementPeople>, 'capabilities' | 'navigate' | 'savedQuery' | 'onQueryChange'> & {
  row: SettlementDetail;
  occurrence?: string;
  onSelectOccurrence: (occurrence: string) => void;
  onChanged: () => void;
  deny: (error: Error) => void;
  canRetry: boolean;
};

const issueLabels: Record<string, string> = {
  amount_invalid: '金额无效', amount_precision: '金额超过两位小数', identity_text_required: '姓名或证件号无效',
  workbook_invalid: '工作簿无效', sheet_missing: '缺少工作表', header_invalid: '表头不匹配',
  formula_unavailable: '不支持公式', part_time_parse_exhausted: '解析重试用尽', part_time_match_exhausted: '匹配重试用尽',
  part_time_import_failed: '明细导入失败', part_time_match_failed: '人员匹配失败',
  finance_approval_attachment_expired: '附件链接已过期', finance_approval_attachment_unavailable: '附件暂不可获取',
  finance_approval_attachment_too_large: '附件过大', part_time_archive_failed: '附件归档失败',
  part_time_archive_corrupt: '归档文件损坏', part_time_attachment_changed: '发佣附件已变更，请财务核对',
  part_time_attachment_missing: '来源附件缺失', part_time_manifest_unavailable: attachmentStates.UNAVAILABLE,
};

export function AttachmentDownload({ recordId, attachment, deny }: { recordId: number; attachment: Attachment; deny: CommissionProps['deny'] }) {
  const mutation = useMutation(deny);
  if (attachment.status !== 'CONTROLLED') return <span>{attachment.reason || '未归档'}</span>;
  return <Space wrap><Button loading={mutation.pending} onClick={() => void mutation.run(() => settlementApi.download(recordId, attachment.attachment_index), blob => {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = attachment.name || `approval-${recordId}-${attachment.ordinal}.bin`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  })}>下载附件</Button>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Space>;
}

function ProcessingStatus({ item }: { item: Processing }) {
  const stages = [
    ['附件归档', item.archive_status, item.archive_error_code],
    ['解析状态', item.parse_status, item.parse_error_code],
    ['人员匹配', item.match_status, item.match_error_code],
  ];
  return <>
    <dl className="payment-processing-facts">
      {stages.map(([label, state, error]) => <div key={label}><dt>{label}</dt><dd>{processingStateLabel(state)}{error && <span className="payment-issue"> · {issueLabels[error] ?? error}</span>}</dd></div>)}
      <div><dt>明细合计</dt><dd>{item.detail_total ?? '未知'}</dd></div>
      <div><dt>工作表</dt><dd>{item.sheet_name || '—'}</dd></div>
    </dl>
    {!!item.issues.length && <Alert type="warning" showIcon title="解析异常" description={<ul className="payment-issues">{item.issues.map((issue, index) =>
      <li key={index}>{[issue.row_number == null ? '' : `第 ${issue.row_number} 行`, issue.column, issueLabels[issue.code] ?? issue.code].filter(Boolean).join(' · ')}</li>)}</ul>} />}
  </>;
}

export function SettlementCommission({ row, occurrence, onSelectOccurrence, capabilities, canRetry, navigate, savedQuery, onQueryChange, onChanged, deny }: CommissionProps) {
  const mutation = useMutation(deny);
  const [dialog, setDialog] = useState<'processing' | 'history'>();
  const byKey = new Map<string, { ordinal: number | null; label: string; processing?: Processing; attachment?: Attachment }>();
  for (const item of row.processing) byKey.set(item.occurrence_key, {
    ordinal: item.attachment_ordinal, label: attachmentLabel(item.attachment_ordinal, item.attachment_name, item.occurrence_key), processing: item,
  });
  for (const attachment of row.attachments) {
    if (canOpenOriginal(attachment.field_access, 'attachments')) byKey.set(attachment.occurrence_key, {
      ...byKey.get(attachment.occurrence_key), ordinal: attachment.ordinal,
      label: attachmentLabel(attachment.ordinal, attachment.name, attachment.occurrence_key), attachment,
    });
  }
  const options = [...byKey].sort(([, a], [, b]) => (a.ordinal ?? Infinity) - (b.ordinal ?? Infinity)).map(([value, item]) => ({ value, label: item.label }));
  const selected = occurrence && byKey.has(occurrence) ? occurrence : options[0]?.value;
  const current = selected ? byKey.get(selected) : undefined;
  return <div className="payment-commission-pane">
    <section aria-label="发佣附件" className="payment-attachment">
      <div className="payment-section-bar">
        <Space wrap><h2>发佣附件</h2>{options.length > 1
          ? <Select aria-label="选择附件" value={selected} options={options} onChange={onSelectOccurrence} className="payment-file-select" />
          : <span>{current?.label ?? (row.attachment_read_status === 'UNAVAILABLE' ? attachmentStates.UNAVAILABLE : '暂无附件')}</span>}</Space>
        <Space wrap>{current?.attachment && <AttachmentDownload key={selected} recordId={row.id} attachment={current.attachment} deny={deny} />}
          {current?.processing && <Button onClick={() => setDialog('processing')}>{current.processing.issues.length ? '解析异常' : '处理详情'}</Button>}
          {canRetry && <Button loading={mutation.pending} onClick={() => void mutation.run(() => settlementApi.retry(row.id, row.version), onChanged)}>重试处理</Button>}
          <Button onClick={() => setDialog('history')}>关联历史</Button></Space>
      </div>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
    </section>
    <PartTimeSettlementPeople key={selected} recordId={row.id} attachmentOccurrence={selected} capabilities={capabilities} navigate={navigate}
      savedQuery={savedQuery} onQueryChange={onQueryChange} onChanged={onChanged} />
    {dialog === 'processing' && current?.processing && <Modal open title="处理详情" footer={null} onCancel={() => setDialog(undefined)}>
      <strong>{current.label}</strong><ProcessingStatus item={current.processing} />
    </Modal>}
    {dialog === 'history' && <Modal open title="关联历史" width={720} footer={null} onCancel={() => setDialog(undefined)}
      styles={{body: {maxHeight: '65dvh', overflow: 'auto'}}}>
      <Table size="small" rowKey="id" dataSource={row.history} pagination={false} scroll={{ x: 520 }} locale={{ emptyText: '暂无历史' }} columns={[
        { title: '人员编号', dataIndex: 'subject_code' }, { title: '操作人', dataIndex: 'actor' },
        { title: '时间', dataIndex: 'created_at', render: formatDateTime },
        { title: '确认结果', render: (_, item) => item.confirmation_available && canRevealIdentity(capabilities)
          ? <ProtectedValue key={item.id} label="查看结果" load={async () => (await settlementApi.confirmation(item.id)).confirmation_result} /> : '—' },
      ]} />
    </Modal>}
  </div>;
}
