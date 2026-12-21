import { useCallback, useState } from 'react';
import { Alert, Button, Descriptions, Form, Input, Modal, Select, Space, Table, Typography } from 'antd';
import { TaxCorrectionContext } from './TaxCorrectionContext';
import { ApiError } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { monthlyTrialApi, type Batch, type BatchRow, type ReviewInput } from './monthlyTrialApi';
import { type OnPayrollDenied, usePayrollAction, usePayrollRead } from './monthlyTrialRequests';

type Decision = ReviewInput['decision'];
type Intent = { kind: 'review'; row: BatchRow; decision: Decision } | { kind: 'confirm' };
type DetailProps = { id: number; canManage: boolean; canConfirm: boolean; canCorrect: boolean; onClose: () => void;
  onDenied: OnPayrollDenied; onChanged: () => void; onConfirmed: (id: number) => void };
const decisions: Record<Decision, string> = { SELECT_CANDIDATE: '选择候选人员', SELECT_PART: '选择申报分项', MERGE_TAX_SLIPS: '合并汇总', VERIFY_TAX_SLIPS: '分拆核对' };
const money = (value: string | null | undefined) => value ?? '—';
const templates: Record<string, string> = { TAX_A: '个税 A', TAX_B1: '个税 B1', TAX_B2: '个税 B2', TAX_B3: '个税 B3', FUND_CHONGQING: '重庆公积金', FUND_CHENGDU: '成都公积金' };
const issues: Record<string, string> = {
  filing_recheck_required: '申报分项已变更，请核对原税单',
  filing_part_ambiguous: '请选择本张税单对应的已核实申报分项',
  filing_unconfirmed: '申报分项未确认或已失效', filing_total_mismatch: '各主体申报收入合计与整月报税工资不符',
  filing_part_mismatch: '申报分项或收入金额不符', filing_project_missing: '缺少所得项目',
  filing_part_duplicate: '同一申报分项重复导入',
  filing_template_instead_of_result: '这是报税底表，请选择含应补退税额的个税结果表',
  ambiguous_person: '匹配到多名人员', person_not_found: '未找到匹配人员', multiple_tax_slips: '同一人有多张税单', duplicate_fund_record: '重复缴存记录',
  name_mismatch: '姓名不符', taxable_wage_mismatch: '报税工资不符', tax_type_mismatch: '报税类型不符', tax_type_unconfirmed: '报税类型待核',
  candidate_identity_incomplete: '候选人员身份资料不全', entity_mismatch: '主体与模板不符', invalid_document: '证件信息无法核验',
  fund_status_unconfirmed: '缴存状态待核', fund_month_mismatch: '缴存月份不符', fund_amount_mismatch: '缴存金额不符',
  fund_type_unconfirmed: '请确认公积金是正常缴存还是补缴', fund_backpay_receipt_unconfirmed: '缺少同人、同主体、同费款月的补缴成功回执',
  inactive_fund_overpayment: '已封存或未在保人员出现正常实缴', fund_roster_duplicate_source: '缴存名单与回执重复', fund_roster_conflicting_sources: '缴存名单与回执不一致', fund_receipt_entity_conflict: '回执主体冲突', fund_period_owner_conflict: '已入账的工资月或费款月不一致',
  duplicate_file: '批内文件重复', empty_details: '没有有效明细', unknown_template: '未识别模板', invalid_amount: '金额格式无效',
  import_configuration_missing: '尚未配置财务导入规则', import_configuration_invalid: '财务导入配置无效',
  fee_month_mapping_unconfirmed: '工资月与费款月的对应关系尚未确认', source_attribution_unconfirmed: '请确认原文件所属公司和月份',
  fund_roster_unconfirmed: '缴存名单尚未核准', tax_scope_unconfirmed: '申报范围尚未核准', entity_disabled_or_missing: '有关主体不可用',
  configuration_changed: '导入配置已变更，请重新上传检查', roster_or_au_changed: '人员名单或报税工资已变更，请重新上传检查',
  correction_version_unavailable: '原工资版本已变化，请重新核对', correction_requires_whole_tax_source: '请单独上传整月更正税单，勿混入公积金或分段税单',
  correction_replacement_unconfirmed: '请先在系统中指定这张更正税单要替换的原税单',
  replaced_tax_source_not_active: '要替换的原税单已不在该员工的有效税单中',
  duplicate_tax_replacement: '同一张原税单不能被多张更正税单重复替换',
  unreplaced_tax_source_incompatible: '保留的原税单不符合当前报税或合并规则',
  original_whole_tax_not_in_reopened_version: '原工资版本未使用这笔整月税单，不能以本批替换',
  duplicate_tax_source: '同一源文件内同一人员重复，请更正文件，不能合并',
  deduction_already_confirmed: '同人同项扣款已确认', file_already_confirmed: '源文件已确认导入',
  month_not_sealed: '本月考勤尚未封口', salary_month_locked: '本月工资已归档',
  file_size_invalid: '文件为空或过大', file_format_mismatch: '文件格式与扩展名不符', header_mismatch: '表头与模板不符',
  unsupported_extension: '不支持该 Excel 文件格式', invalid_workbook: 'Excel 文件无法读取', unsupported_workbook_content: 'Excel 文件含不支持的内容',
  ambiguous_template: '模板不唯一', tax_a_footer_unconfirmed: '个税表尾信息待核', remuneration_header_unconfirmed: '劳务报酬列表头待核',
};
const issueText = (code: string) => issues[code] ?? code;

function importErrorText(message: string) {
  // 确认前资料可能已变更，接口会把多项原因放在同一条错误里。
  return message.replace(/\b[a-z_]+(?:, [a-z_]+)*$/g, codes => codes.split(', ').map(issueText).join('、'));
}

function candidateLabel(candidate: BatchRow['candidates'][number]) {
  const tail = candidate.document_tail ? ` · 证件尾号 ${candidate.document_tail.slice(-4)}` : '';
  return `${candidate.employee_no || `人员 #${candidate.person_id}`}${tail} · 分项金额 ${money(candidate.filing_amount)} · 整月报税工资 ${money(candidate.taxable_wage)}`;
}

type Part = NonNullable<BatchRow['filing_parts']>[number];
const partLabel = (p: Part) => [p.tax_type, p.project, p.amount].filter(Boolean).join(' · ');

function TaxEvidence({ row }: { row: BatchRow }) {
  return <>
    {!!row.filing_parts?.length && <ul aria-label="申报分项明细">{row.filing_parts.map(p =>
      <li key={p.id}>{p.id === row.filing_part_id && '已选择 · '}{partLabel(p)}</li>)}</ul>}
    {!!row.related_slips?.length && <ul aria-label="已确认税单">{row.related_slips.map((s, i) =>
      <li key={i}>批次 #{s.batch_id} · 主体 #{s.entity_id} · {templates[s.template] ?? s.template} {s.project} · 收入 {s.amount} · 应补退税额 {s.tax}</li>)}</ul>}
  </>;
}

function BatchAction({ batch, intent, draftRevision, onCancel, onDenied, onApplied, onReload }: {
  batch: Batch; intent: Intent; draftRevision?: number; onCancel: () => void; onDenied: OnPayrollDenied; onApplied: (result: Batch) => void; onReload: () => void;
}) {
  const [personId, setPersonId] = useState<number>();
  const [partId, setPartId] = useState<string>();
  const [reason, setReason] = useState('');
  const action = usePayrollAction(onDenied);
  const row = intent.kind === 'review' ? intent.row : undefined;
  const siblingSlips = row?.person_id ? batch.rows.filter(peer =>
    peer.id !== row.id && peer.person_id === row.person_id && peer.template.startsWith('TAX_')) : [];
  const choosePerson = intent.kind === 'review' && intent.decision === 'SELECT_CANDIDATE';
  const choosePart = intent.kind === 'review' && intent.decision === 'SELECT_PART';
  const parts = row?.filing_parts ?? [];
  const candidates = row?.candidates.filter(candidate => candidate.selectable) ?? [];
  const conflict = action.error instanceof ApiError && action.error.status === 409;
  const valid = batch.status === 'REVIEW' && (intent.kind === 'confirm' ? batch.can_confirm :
    row?.allowed_decisions.includes(intent.decision) && reason.trim() && (!choosePerson || candidates.some(candidate => candidate.person_id === personId)) &&
    (!choosePart || parts.some(part => part.id === partId)));
  function submit() {
    if (!valid || conflict) return;
    void action.run(idempotency_key => {
      const receipt = { expected_version: batch.version, idempotency_key };
      if (intent.kind === 'confirm') return monthlyTrialApi.confirm(batch.id, { ...receipt, ...(batch.corrects_version != null ? {corrects_version: batch.corrects_version, expected_draft_revision: draftRevision} : {}) });
      return monthlyTrialApi.review(batch.id, { ...receipt, row_id: intent.row.id, decision: intent.decision,
        ...(choosePerson ? { person_id: personId } : {}), ...(choosePart ? { filing_part_id: partId } : {}), reason: reason.trim() });
    }, onApplied);
  }
  return <Modal open title={intent.kind === 'confirm' ? `确认导入批次 #${batch.id}` : `${decisions[intent.decision]} · 文件 ${intent.row.file_index} 第 ${intent.row.number} 行`}
    okText={intent.kind === 'confirm' ? '确认导入并刷新试算' : '提交本行复核'} cancelText="返回" onCancel={() => { if (!action.pending) onCancel(); }}
    okButtonProps={{ disabled: !valid || conflict }} confirmLoading={action.pending} onOk={submit}>
    <Typography.Paragraph>工资归属月 {batch.salary_month} · 费款所属月 {batch.fee_month} · 主体 #{batch.entity_id} · 版本 V{batch.version}</Typography.Paragraph>
    {batch.corrects_version != null && <Alert type="warning" showIcon title={`${batch.corrects_version ? `替换原版本 V${batch.corrects_version}` : '归档前更正税单'}${draftRevision === undefined ? '' : `（当前修改次数 ${draftRevision}）`}`} description="新税单会单独保存，原工资版本保持不变，不会自动归档。" />}
    {intent.kind === 'confirm' ? <Alert type="info" showIcon title="请确认已逐行核对本批数据。" description="确认后，核对通过的代扣数据会更新到本月月薪试算，不会触发归档或打款。" /> :
      <Form layout="vertical" disabled={action.pending || conflict}>
        {intent.row.template.startsWith('TAX_') && <>
          <div>{templates[intent.row.template]} {intent.row.income_project} · 收入 {money(intent.row.reported_wage)} · 应补退税额 {money(intent.row.reported_tax)}</div>
          {!!siblingSlips.length && <ul aria-label="同批其他税单">{siblingSlips.map(peer => <li key={peer.id}>
            文件 {peer.file_index} 第 {peer.number} 行 · {templates[peer.template]} {peer.income_project} · 收入 {money(peer.reported_wage)} · 应补退税额 {money(peer.reported_tax)}
          </li>)}</ul>}
          <TaxEvidence row={intent.row} />
        </>}
        {choosePart && <Form.Item label="申报分项" required><Select aria-label="申报分项" value={partId}
          onChange={(id: string) => { action.reset(); setPartId(id); }} options={parts.map(p => ({ value: p.id, label: partLabel(p) }))} /></Form.Item>}
        {choosePerson && <Form.Item label="候选人员" required><Select aria-label="候选人员" placeholder="选择已核实的人员" value={personId}
          onChange={(id: number) => { action.reset(); setPersonId(id); }} options={candidates.map(c => ({ value: c.person_id, label: candidateLabel(c) }))} /></Form.Item>}
        <Form.Item label="复核原因" required><Input.TextArea aria-label="复核原因" rows={3} value={reason} maxLength={500}
          onChange={event => { action.reset(); setReason(event.target.value); }} /></Form.Item>
      </Form>}
    {action.error && <Alert type="error" showIcon title={importErrorText(action.error.message)} action={conflict && <Button onClick={onReload}>读取最新批次</Button>} />}
  </Modal>;
}

function BatchWorkspace({ initial, canManage, canConfirm, canCorrect, onClose, onChanged, onConfirmed, onDenied, onReload }: Omit<DetailProps, 'id'> & { initial: Batch; onReload: () => void }) {
  const [batch, setBatch] = useState(initial);
  const [intent, setIntent] = useState<Intent>();
  const [confirmationBlocked, setConfirmationBlocked] = useState(false);
  const reviewing = batch.status === 'REVIEW';
  function applied(updated: Batch) {
    setBatch(updated);
    setIntent(undefined);
    if (intent?.kind === 'confirm' && updated.status === 'CONFIRMED') { onConfirmed(updated.id); return; }
    setConfirmationBlocked(intent?.kind === 'confirm');
    onChanged();
  }
  if (intent) {
    const dialog = (revision?: number) => <BatchAction key={`${batch.version}/${intent.kind}`} batch={batch} intent={intent} draftRevision={revision} onDenied={onDenied}
      onCancel={() => setIntent(undefined)} onApplied={applied} onReload={onReload} />;
    return batch.corrects_version != null && intent.kind === 'confirm' ? <TaxCorrectionContext month={batch.salary_month} expectedVersion={batch.corrects_version} onClose={() => setIntent(undefined)} onDenied={onDenied}>{(_, revision) => dialog(revision)}</TaxCorrectionContext> : dialog();
  }
  return <Modal open width={1200} title={`财务导入批次 #${batch.id}`} onCancel={onClose} styles={{ body: { maxHeight: '70vh', overflowY: 'auto' } }}
    footer={<Space><Button onClick={onClose}>关闭</Button><Button onClick={onReload}>刷新批次</Button>
      {canConfirm && (batch.corrects_version == null || canCorrect) && reviewing && <Button type="primary" disabled={!batch.can_confirm} onClick={() => setIntent({ kind: 'confirm' })}>确认导入</Button>}
    </Space>}>
    <Space orientation="vertical" style={{ width: '100%' }}>
      <Descriptions size="small" bordered items={[
        { key: 'month', label: '工资归属月', children: batch.salary_month }, { key: 'fee', label: '费款所属月', children: batch.fee_month },
        { key: 'entity', label: '公司主体编号', children: batch.entity_id }, { key: 'status', label: '导入状态', children: reviewing ? '待确认' : '已确认' },
        { key: 'version', label: '批次版本', children: `V${batch.version}` }, { key: 'rows', label: '明细行数', children: batch.row_count },
      ]} />
      {(confirmationBlocked || (reviewing && canConfirm && !batch.can_confirm) || batch.issues.length > 0) && <Alert showIcon type="warning"
        title={confirmationBlocked ? '暂未通过核对，请先处理下方异常项。' : '请核对本批次的异常项和每行检查结果。'}
        description={batch.issues.map(issueText).join('；') || undefined} />}
      <Descriptions title="系统汇总核对（元）" size="small" items={[
        { key: 'tax', label: '个税', children: money(batch.totals.tax) },
        { key: 'personal', label: '个人公积金', children: money(batch.totals.personal_fund) },
        { key: 'employer', label: '单位公积金', children: money(batch.totals.employer_fund) },
      ]} />
      <Typography.Text strong>文件核验</Typography.Text>
      <Table size="small" rowKey="index" pagination={false} dataSource={batch.files} columns={[
        { title: '文件序号', dataIndex: 'index' }, { title: '模板', render: (_, file) => file.template && (templates[file.template] ?? file.template) || '待核' },
        { title: '缴存分类', dataIndex: 'contribution_type', render: (value: string | null) => value === 'BACKPAY' ? '补缴（有回执）' : value === 'NORMAL' ? '正常缴存' : '—' },
        { title: '文件校验码', dataIndex: 'fingerprint', render: (hash: string) => <Typography.Text copyable ellipsis={{ tooltip: hash }} style={{ maxWidth: 180 }}>{hash}</Typography.Text> },
        { title: '文件问题', render: (_, file) => [...new Set([...(file.issue ? [file.issue] : []), ...file.issues])].map(issueText).join('；') || '无' },
      ]} />
      <Typography.Text strong>逐行核对明细</Typography.Text>
      <Table<BatchRow> size="small" rowKey="id" scroll={{ x: 1280 }} pagination={{ pageSize: 20, showSizeChanger: false }} dataSource={batch.rows}
        locale={{ emptyText: '本批暂无明细' }} columns={[
          { title: '文件 / 行', key: 'source', render: (_, r) => `${r.file_index} / ${r.number}` },
          { title: '人员编号', key: 'person', render: (_, r) => r.person_id ?? '待匹配' },
          { title: '所得项目', dataIndex: 'income_project', render: text => text || '—' },
          { title: '申报收入', dataIndex: 'reported_wage', render: money },
          { title: '整月收入差额', dataIndex: 'filing_difference', render: money },
          { title: '应补退税额', dataIndex: 'reported_tax', render: money },
          { title: '个人缴存', dataIndex: 'reported_personal', render: money }, { title: '单位缴存', dataIndex: 'reported_employer', render: money },
          { title: '核验结果', key: 'issue', render: (_, r) => `${r.sealed ? '封存 · ' : ''}${r.retained ? '保留原单' : r.issue ? issueText(r.issue) : '本行无异常'}` },
          ...(canManage && reviewing ? [{ title: '人工复核', key: 'actions', render: (_: unknown, r: BatchRow) => {
            if (r.retained) return '—';
            const options = r.allowed_decisions.filter(d => Object.hasOwn(decisions, d) && (d !== 'SELECT_PART' || r.filing_parts?.length) && (d !== 'SELECT_CANDIDATE' || r.candidates.some(c => c.selectable)));
            return options.length ? <Space wrap>{options.map(decision => <Button key={decision} size="small"
              onClick={() => setIntent({ kind: 'review', row: r, decision })}>{decisions[decision]}</Button>)}</Space> : r.issue?.startsWith('filing_') ? '需核对申报资料' : r.issue ? '需修改原表后重新上传' : '—';
          } }] : []),
        ]} expandable={{ rowExpandable: r => Boolean(r.original_issue || r.candidates.length || r.filing_parts?.length || r.related_slips?.length), expandedRowRender: r => <>
          {r.original_issue && <div>初检问题：{issueText(r.original_issue)}</div>}
          <TaxEvidence row={r} />
          {r.candidates.length > 0 && <ul aria-label="候选人员提示">{r.candidates.map(c => <li key={c.person_id}>{candidateLabel(c)}{!c.selectable && '（仅供核对）'}</li>)}</ul>}
        </> }} />
    </Space>
  </Modal>;
}

export function StatutoryBatchDetail({ id, ...props }: DetailProps) {
  const detail = usePayrollRead(useCallback((signal: AbortSignal) => monthlyTrialApi.batch(id, signal), [id]), props.onDenied);
  if (detail.error || !detail.data) return <Modal open title={`财务导入批次 #${id}`} onCancel={props.onClose} footer={<Button onClick={props.onClose}>关闭</Button>}>
    <ResourceState error={detail.error} reload={detail.reload} />
  </Modal>;
  return <BatchWorkspace {...props} initial={detail.data} onReload={detail.reload} />;
}
