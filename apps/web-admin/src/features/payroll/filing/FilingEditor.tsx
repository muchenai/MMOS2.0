import { useState } from 'react';
import { Alert, Button, Col, Descriptions, Form, Input, Modal, Row, Select, Space, Typography } from 'antd';
import { ApiError } from '../../projects/api';
import { usePayrollCommand, type OnPayrollDenied } from '../monthlyTrialRequests';
import { filingApi, type FilingPart, type FilingRow, type Ledger } from './api';

type Props = { row: FilingRow; ledger: Ledger; onDenied: OnPayrollDenied; close: () => void; reload: () => void };
type Draft = Pick<FilingPart, 'project' | 'amount'> & Partial<Pick<FilingPart, 'entity_id' | 'tax_type'>>;
const ordinary = ['工资薪金', '连续劳务', '非连续劳务'] as const;
const choices = (values: readonly string[]) => values.map(value => ({ value, label: value }));

// 申报分项按分核对，空值与确认零元必须区分。
function cents(value: string | null) {
  if (!value || !/^(0|[1-9]\d{0,11})(\.\d{1,2})?$/.test(value)) return null;
  const [whole, fraction = ''] = value.split('.');
  return BigInt(whole + fraction.padEnd(2, '0'));
}
function money(amount: bigint) {
  const absolute = amount < 0n ? -amount : amount;
  return `${amount < 0n ? '-' : ''}${absolute / 100n}.${String(absolute % 100n).padStart(2, '0')}`;
}

function initialParts(row: FilingRow): Draft[] {
  if (row.parts.length) return row.parts;
  return [{
    entity_id: row.entity_id ?? undefined,
    tax_type: ordinary.find(type => type === row.tax_type),
    project: '', amount: row.au ?? '',
  }];
}

function validateParts(drafts: Draft[], ledger: Ledger) {
  const parts: FilingPart[] = [];
  let sum = 0n;
  for (const { entity_id, tax_type, project, amount } of drafts) {
    if (!entity_id || !ledger.entities.some(e => e.id === entity_id && e.can_prepare)) return '请选择报税主体';
    if (!tax_type) return '请选择收入类型';
    if (tax_type !== '工资薪金' && !ledger.projects[tax_type]?.includes(project)) return '请选择所得项目';
    if (parts.some(p => p.entity_id === entity_id && p.tax_type === tax_type && p.project === project)) return '同一主体的收入分项重复';
    const value = cents(amount);
    if (value === null) return '分项金额须为非负数，最多两位小数';
    sum += value;
    parts.push({ entity_id, tax_type, project, amount: money(value) });
  }
  return { sum, parts };
}

export function FilingEditor({ row, ledger, close, reload, onDenied }: Props) {
  const [documentType, setDocumentType] = useState(row.document_type);
  const [drafts, setDrafts] = useState(() => initialParts(row));
  const [compensation, setCompensation] = useState(row.compensation ?? '');
  const [sourceIndex, setSourceIndex] = useState(() => row.parts.findIndex(p =>
    p.entity_id === row.compensation_entity_id && p.tax_type === row.compensation_tax_type && p.project === row.compensation_project));
  const [reason, setReason] = useState('');
  const write = usePayrollCommand(onDenied);
  const conflict = write.error instanceof ApiError && write.error.status === 409;
  const au = cents(row.au);
  const aq = cents(row.aq);
  const needsConfirmation = aq !== null && aq > 0n;
  const separate = needsConfirmation ? cents(compensation) : 0n;
  const source = drafts.length === 1 ? 0 : sourceIndex;
  const debit = separate && separate > 0n ? drafts[source] : undefined;
  const needsAuthority = needsConfirmation || row.compensation !== null;
  const entities = ledger.entities.filter(e => e.can_prepare && (!needsAuthority || e.can_confirm_compensation));
  const checked = validateParts(drafts, ledger);
  const difference = typeof checked !== 'string' && au !== null && separate !== null ? checked.sum + separate - au : null;
  function validationError() {
    if (row.au == null || row.au === '') return '当前报税工资尚未生成，请先完善月薪试算后再确认申报';
    if (au === null) return '当前报税工资金额异常，请先在月薪试算中核对';
    if (aq === null) return '离职赔偿金数据缺失或异常，请先在月薪试算中核对';
    if (!ledger.document_types.includes(documentType)) return '请选择证件类型';
    if (separate === null || separate > aq) return '请确认单报金额，范围为 0 至离职赔偿金，最多两位小数';
    if (typeof checked === 'string') return checked;
    if (separate && !debit) return '请选择单报扣减分项';
    if (checked.parts.some(p => !entities.some(e => e.id === p.entity_id))) return '当前主体无单报确认权限';
    if (difference !== 0n) return '普通收入与单报金额合计应等于报税工资';
    if (row.version && !reason.trim()) return '请填写更正原因';
  }
  const error = validationError();
  function submit() {
    if (error || conflict || typeof checked === 'string' || separate === null) return;
    const request = {
      month: ledger.month, person_id: row.person_id, expected_version: row.version, source_digest: row.source_digest,
      document_type: documentType, parts: checked.parts, reason: reason.trim(),
      compensation: needsConfirmation ? money(separate) : null, compensation_entity_id: debit?.entity_id ?? null,
      compensation_tax_type: debit?.tax_type ?? null, compensation_project: debit?.project ?? '',
    };
    void write.send(JSON.stringify(request), key => filingApi.confirm({ ...request, idempotency_key: key }), reload);
  }
  function update(index: number, patch: Partial<Draft>) {
    write.reset();
    if (sourceIndex === index && !('amount' in patch)) setSourceIndex(-1);
    setDrafts(drafts.map((part, i) => i === index ? { ...part, ...patch } : part));
  }
  function changeCompensation(value: string) {
    setCompensation(value);
    const next = cents(value);
    if (drafts.length === 1 && au !== null && next !== null && next <= au) update(0, { amount: money(au - next) });
  }
  return <Modal open width={960} title={`${row.version ? '更正申报' : '确认申报'} · ${row.name} · ${row.employee_no}`}
    okText="确认申报" cancelText="返回" confirmLoading={write.pending} okButtonProps={{ disabled: !!error || conflict }}
    styles={{ body: { maxHeight: '72vh', overflowY: 'auto' } }}
    onOk={submit} onCancel={() => { if (!write.pending) close(); }}>
    <Descriptions size="small" style={{ marginBottom: 12 }} items={[
      { key: 'month', label: '归属月', children: ledger.month },
      { key: 'au', label: '报税工资', children: row.au ?? '尚未生成（请先完善月薪试算）' },
      { key: 'aq', label: '离职赔偿金', children: row.aq },
    ]} />
    <Form layout="vertical" disabled={write.pending || conflict} onChange={write.reset}>
      <Row gutter={12} align="bottom">
        <Col xs={24} sm={10}>
          <Form.Item required label="证件类型"><Select aria-label="证件类型" style={{ width: '100%' }}
            options={choices(ledger.document_types)} value={documentType || undefined} onChange={setDocumentType} /></Form.Item>
        </Col>
        {needsConfirmation && <Col xs={24} sm={7}>
          <Form.Item required label="单报金额"><Input aria-label="单报金额" inputMode="decimal" maxLength={15}
            value={compensation} onChange={e => changeCompensation(e.target.value)} /></Form.Item>
        </Col>}
        {needsConfirmation && drafts.length === 1 && <Col xs={24} sm={7}>
          <Form.Item label=" ">
            <Space><Button onClick={() => changeCompensation('0.00')}>确认零元</Button>
              <Button onClick={() => changeCompensation(row.aq)}>全额单报</Button></Space>
          </Form.Item>
        </Col>}
      </Row>
      {drafts.map((part, index) => <Row gutter={12} align="bottom" key={index}>
        <Col xs={24} sm={6}>
          <Form.Item required label="报税主体"><Select aria-label={`报税主体 ${index + 1}`} style={{ width: '100%' }}
            options={entities.map(e => ({ value: e.id, label: e.name }))} value={part.entity_id}
            onChange={(entity_id: number) => update(index, { entity_id })} /></Form.Item>
        </Col>
        <Col xs={24} sm={4}>
          <Form.Item required label="收入类型"><Select aria-label={`收入类型 ${index + 1}`} style={{ width: '100%' }}
            options={choices(ordinary)} value={part.tax_type} onChange={(tax_type: FilingPart['tax_type']) => update(index, { tax_type, project: '' })} /></Form.Item>
        </Col>
        <Col xs={24} sm={7}>
          <Form.Item required={!!part.tax_type && part.tax_type !== '工资薪金'} label="所得项目">
            <Select aria-label={`所得项目 ${index + 1}`} style={{ width: '100%' }} disabled={!part.tax_type || part.tax_type === '工资薪金' || write.pending || conflict}
              value={part.project || undefined} options={choices(ledger.projects[part.tax_type ?? ''] ?? [])} onChange={(project: string) => update(index, { project })} />
          </Form.Item>
        </Col>
        <Col xs={24} sm={drafts.length > 1 ? 5 : 7}>
          <Form.Item required label="普通收入"><Input aria-label={`普通收入 ${index + 1}`} inputMode="decimal" maxLength={15}
            style={{ width: '100%' }} value={part.amount} onChange={e => update(index, { amount: e.target.value })} /></Form.Item>
        </Col>
        {drafts.length > 1 && <Col xs={24} sm={2}>
          <Form.Item label=" "><Button danger aria-label={`删除分项 ${index + 1}`} onClick={() => {
            setDrafts(drafts.filter((_, i) => i !== index)); setSourceIndex(-1);
          }}>删除</Button></Form.Item>
        </Col>}
      </Row>)}
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 12, marginBottom: 16 }}>
        <Button disabled={drafts.length >= 100 || write.pending || conflict} onClick={() => {
          setDrafts([...drafts, { entity_id: row.entity_id ?? undefined, project: '', amount: '' }]);
          setSourceIndex(-1);
        }}>新增分项</Button>
        {typeof checked !== 'string' && <Typography.Text>普通收入合计 {money(checked.sum)}</Typography.Text>}
        {difference !== null && <Typography.Text type={difference === 0n ? 'success' : 'danger'}>整月差额 {money(difference)}</Typography.Text>}
      </div>
      {separate !== null && separate > 0n && drafts.length > 1 && <Form.Item required label="单报扣减分项">
        <Select aria-label="单报扣减分项" value={source >= 0 ? source : undefined} onChange={setSourceIndex}
          options={drafts.map((part, i) => ({
            value: i, label: [entities.find(e => e.id === part.entity_id)?.name, part.tax_type, part.project, part.amount].filter(Boolean).join(' · '),
          }))} />
      </Form.Item>}
      <Form.Item label={row.version ? '更正原因' : '备注'} required={!!row.version}>
        <Input.TextArea aria-label={row.version ? '更正原因' : '备注'} maxLength={500} value={reason} onChange={e => setReason(e.target.value)} />
      </Form.Item>
    </Form>
    {error && <Alert showIcon type="warning" title={`当前不可提交确认申报：${error}`} />}
    {write.error && <Alert showIcon type="error" title={write.error.message} action={conflict && <Button onClick={reload}>读取最新资料</Button>} />}
  </Modal>;
}
