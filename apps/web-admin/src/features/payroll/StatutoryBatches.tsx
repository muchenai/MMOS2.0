import { useCallback, useRef, useState } from 'react';
import { Alert, Button, DatePicker, Form, Modal, Select, Space, Table, Typography } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { ResourceState } from '../projects/ResourceState';
import { monthlyTrialApi } from './monthlyTrialApi';
import { type OnPayrollDenied, usePayrollAction, usePayrollRead } from './monthlyTrialRequests';
import { StatutoryBatchDetail } from './StatutoryBatchDetail';

import { TaxCorrectionContext } from './TaxCorrectionContext';

function StageBatch({ month, correctsVersion, onClose, onStaged, onDenied }: {
  month: string; correctsVersion?: number; onClose: () => void; onStaged: (id: number) => void; onDenied: OnPayrollDenied;
}) {
  const entities = usePayrollRead(monthlyTrialApi.entities, onDenied);
  const [entityId, setEntityId] = useState<number>();
  const [feeMonth, setFeeMonth] = useState<Dayjs | null>(() => dayjs(`${month}-01`));
  const [fundType, setFundType] = useState<'NORMAL' | 'BACKPAY'>('NORMAL');
  const [files, setFiles] = useState<File[]>([]);
  const picker = useRef<HTMLInputElement>(null);
  const action = usePayrollAction(onDenied);
  const ready = entityId !== undefined && feeMonth !== null && files.length > 0;
  function stage() {
    if (!ready) return;
    void action.run(idempotency_key => monthlyTrialApi.stage({
      salary_month: month, fee_month: feeMonth.format('YYYY-MM'), entity_id: entityId, idempotency_key,
      ...(correctsVersion != null ? {corrects_version: correctsVersion} : {}),
      ...(correctsVersion == null && fundType === 'BACKPAY' ? {fund_contribution_type: 'BACKPAY'} : {}),
    }, files), batch => onStaged(batch.id));
  }
  return <Modal open title={correctsVersion != null ? (correctsVersion ? `预检更正税单 · 原快照 V${correctsVersion}` : '预检首次归档前更正税单') : '新建财务导入预检'} okText="开始预检" cancelText="取消" onOk={stage} okButtonProps={{ disabled: !ready }}
    confirmLoading={action.pending} onCancel={() => { if (!action.pending) onClose(); }}>
    {entities.error || !entities.data ? <ResourceState error={entities.error} reload={entities.reload} /> : <Form layout="vertical" disabled={action.pending}>
      <Typography.Paragraph>工资归属月 {month}{correctsVersion != null && (correctsVersion ? ` · 更正原快照 V${correctsVersion}，请上传同主体、同费款月的整月个税新原件。` : ' · 首次归档前更正税单，请上传同主体、同费款月的整月个税新原件。')}</Typography.Paragraph>
      <Form.Item label="费款所属月" required extra="默认与工资归属月 M 一致（M 月薪资默认扣 M 月五险一金与个税）；若全局偏移配置为次月可切换。"><DatePicker picker="month" aria-label="费款所属月" placeholder="请选择费款所属月" value={feeMonth}
        onChange={value => { action.reset(); setFeeMonth(value); }} /></Form.Item>
      <Form.Item label="申报或缴存主体" required><Select aria-label="申报或缴存主体" value={entityId} placeholder="请选择实际申报或缴存主体"
        onChange={(id: number) => { action.reset(); setEntityId(id); }} options={entities.data.items.map(entity => ({ value: entity.id, label: entity.name }))} /></Form.Item>
      {correctsVersion == null && <Form.Item label="公积金缴存分类" extra="上传个税申报表时自动忽略此项；上传独立公积金补缴表时请选择补缴。"><Select aria-label="公积金缴存分类" value={fundType}
        onChange={(v: 'NORMAL' | 'BACKPAY') => { action.reset(); setFundType(v); }} options={[{ value: 'NORMAL', label: '正常缴存（默认）' }, { value: 'BACKPAY', label: '公积金补缴' }]} /></Form.Item>}
      {entities.data.items.length === 0 && <Alert showIcon type="warning" title="暂无可用主体，请先核实主体配置。" />}
      <Form.Item label="个税或公积金文件" required extra="同一主体、同一费款月的多份 .xls 或 .xlsx 可一起预检。">
        <input ref={picker} hidden type="file" aria-label="个税或公积金文件" accept=".xls,.xlsx" multiple disabled={action.pending}
          onChange={event => { action.reset(); setFiles(Array.from(event.target.files ?? [])); }} />
        <Space><Button onClick={() => picker.current?.click()}>选择文件</Button><span>已选 {files.length} 份</span></Space>
      </Form.Item>
    </Form>}
    {action.error && <Alert type="error" showIcon title={action.error.message} />}
  </Modal>;
}

const pageSize = 20;
function BatchList({ month, page, onPage, onOpen, onDenied }: {
  month: string; page: number; onPage: (page: number) => void; onOpen: (id: number) => void; onDenied: OnPayrollDenied;
}) {
  const list = usePayrollRead(useCallback((signal: AbortSignal) => monthlyTrialApi.batches(month, (page - 1) * pageSize, pageSize, signal), [month, page]), onDenied);
  if (list.error || !list.data) return <ResourceState error={list.error} reload={list.reload} />;
  return <Table rowKey="id" size="small" dataSource={list.data.items} scroll={{ x: 760 }}
    pagination={{ current: page, pageSize, total: list.data.count, onChange: onPage, showSizeChanger: false }}
    locale={{ emptyText: '本工资月暂无财务导入批次' }} columns={[
      { title: '批次', dataIndex: 'id', render: (id: number) => `#${id}` }, { title: '工资归属月', dataIndex: 'salary_month' },
      { title: '费款所属月', dataIndex: 'fee_month' }, { title: '主体编号', dataIndex: 'entity_id' },
      { title: '文件份数', dataIndex: 'file_count' }, { title: '明细行数', dataIndex: 'row_count' },
      { title: '状态', key: 'status', render: (_, batch) => batch.status === 'CONFIRMED' ? '已确认' : '待确认' },
      { title: '操作', key: 'action', render: (_, batch) => <Button size="small" onClick={() => onOpen(batch.id)}>查看批次</Button> },
    ]} />;
}

export function StatutoryBatches({ month, canManage, canConfirm, canCorrect, onDenied, onConfirmed }: {
  month: string; canManage: boolean; canConfirm: boolean; canCorrect: boolean; onDenied: OnPayrollDenied; onConfirmed: (id: number) => void;
}) {
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [selection, setSelection] = useState<number | 'stage' | 'correct'>();
  const staged = (id: number) => { setSelection(id); setPage(1); reload(); };
  const reload = () => setRevision(n => n + 1);
  return <Space orientation="vertical" style={{ width: '100%' }}>
    <Space wrap>
      {canManage && <Button type="primary" onClick={() => setSelection('stage')}>新建导入预检</Button>}
      {canManage && <Button onClick={() => setSelection('correct')}>预检更正税单</Button>}
      <Button onClick={reload}>刷新批次列表</Button>
    </Space>
    <BatchList key={`${page}/${revision}`} month={month} page={page} onPage={setPage} onOpen={setSelection} onDenied={onDenied} />
    {canManage && selection === 'stage' && <StageBatch month={month} onClose={() => setSelection(undefined)} onDenied={onDenied}
      onStaged={staged} />}
    {canManage && selection === 'correct' && <TaxCorrectionContext month={month} onClose={() => setSelection(undefined)} onDenied={onDenied}>
      {version => <StageBatch month={month} correctsVersion={version} onClose={() => setSelection(undefined)} onDenied={onDenied} onStaged={staged} />}
    </TaxCorrectionContext>}
    {typeof selection === 'number' && <StatutoryBatchDetail key={selection} id={selection} canManage={canManage} canConfirm={canConfirm} canCorrect={canCorrect}
      onClose={() => setSelection(undefined)} onDenied={onDenied} onChanged={reload} onConfirmed={onConfirmed} />}
  </Space>;
}
