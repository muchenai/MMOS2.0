import { useCallback, useRef, useState } from 'react';
import { ScrollableListPage } from '@mmos/ui';
import { Alert, Button, Checkbox, DatePicker, Drawer, Empty, Form, Input, Modal, Radio, Select, Space, Spin, Table, Tooltip, Typography } from 'antd';
import dayjs from 'dayjs';
import { erpApi } from '../../../shared/api/client';
import { formatDateTime } from '../../../shared/presentation/dateTime';
import { ResourceState } from '../../projects/ResourceState';
import { ApiError, type Capabilities, result } from '../../projects/api';
import { usePayrollAction, usePayrollRead } from '../monthlyTrialRequests';
import ClosingNotice from './ClosingNotice';

type Action = 'collect' | 'calculate' | 'waive' | 'approval' | 'reopen';
const labels: Record<Action, string> = {
  collect: '同步补贴与培训数据',
  calculate: '执行算薪核对',
  waive: '登记免扣个税',
  approval: '关联飞书审批单',
  reopen: '关联飞书更正审批开启重算',
};
const stateLabels: Record<string, string> = { COLLECTING: '待核对', CALCULATED: '核对通过', LOCKED: '已归档' };
type Fields = { approval?: string; reason?: string; ref?: string; person?: number; active?: boolean; training_ids?: number[]; attest?: boolean };
type RevisionEntry = { id: string; action: string; action_label: string; actor_name: string; target: string; reason: string; evidence_ref: string; created_at: string };
type TrainingOption = { payable_id: number; person_id: number; name: string; employee_no: string; basis_label: string; days: string; amount: string; selected: boolean };
type WaiverCandidate = { person_id: number; name: string; employee_no: string; currently_waived: boolean };
const apiAny = erpApi as unknown as {
  GET: (path: string, init?: Record<string, unknown>) => Promise<{ data?: unknown; error?: unknown; response: Response }>;
};

function ClosingMonth({ month, onMonth, capabilities }: { month: string; onMonth: (m: string) => void; capabilities: Capabilities }) {
  const [denial, setDenial] = useState<Error>();
  const [op, setOp] = useState<Action>();
  const [revisionsOpen, setRevisionsOpen] = useState(false);
  const [revisionsLoading, setRevisionsLoading] = useState(false);
  const [revisionsError, setRevisionsError] = useState('');
  const [revisions, setRevisions] = useState<RevisionEntry[]>([]);
  const [trainingLoading, setTrainingLoading] = useState(false);
  const [trainingError, setTrainingError] = useState('');
  const [trainingOptions, setTrainingOptions] = useState<TrainingOption[]>([]);
  const [waiverLoading, setWaiverLoading] = useState(false);
  const [waiverError, setWaiverError] = useState('');
  const [waiverCandidates, setWaiverCandidates] = useState<WaiverCandidate[]>([]);
  const [attestChecked, setAttestChecked] = useState(false);
  const trainingSeq = useRef(0);
  const waiverSeq = useRef(0);
  const revisionsSeq = useRef(0);
  const [form] = Form.useForm<Fields>();
  const denied = useCallback((e: Error) => {
    setDenial(e);
    setOp(undefined);
    setRevisionsOpen(false);
  }, []);
  const query = usePayrollRead(useCallback((signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/closing/status', { params: { query: { month } }, signal, cache: 'no-store' })), [month]), denied);
  const action = usePayrollAction(denied);
  const data = query.data;

  const loadTrainingOptions = useCallback(async () => {
    const seq = ++trainingSeq.current;
    setTrainingLoading(true);
    setTrainingError('');
    try {
      const res = await result(apiAny.GET('/api/v1/payroll/closing/training-options', { params: { query: { month } }, cache: 'no-store' })) as { items?: TrainingOption[] };
      if (seq !== trainingSeq.current) return;
      const items = Array.isArray(res?.items) ? res.items : [];
      setTrainingOptions(items);
      form.setFieldsValue({ training_ids: items.filter(i => i.selected).map(i => i.payable_id) });
    } catch (err) {
      if (seq !== trainingSeq.current) return;
      if (err instanceof ApiError && [401, 403].includes(err.status)) {
        denied(err);
        return;
      }
      setTrainingOptions([]);
      setTrainingError(err instanceof Error ? err.message : '加载本月已确认培训补贴记录失败，请重试');
    } finally {
      if (seq === trainingSeq.current) setTrainingLoading(false);
    }
  }, [month, form, denied]);

  const loadWaiverCandidates = useCallback(async (keyword = '') => {
    const seq = ++waiverSeq.current;
    setWaiverLoading(true);
    setWaiverError('');
    try {
      const res = await result(apiAny.GET('/api/v1/payroll/closing/waiver-candidates', { params: { query: { month, keyword } }, cache: 'no-store' })) as { items?: WaiverCandidate[] };
      if (seq !== waiverSeq.current) return;
      setWaiverCandidates(Array.isArray(res?.items) ? res.items : []);
    } catch (err) {
      if (seq !== waiverSeq.current) return;
      if (err instanceof ApiError && [401, 403].includes(err.status)) {
        denied(err);
        return;
      }
      setWaiverCandidates([]);
      setWaiverError(err instanceof Error ? err.message : '加载免扣个税候选员工失败，请重试');
    } finally {
      if (seq === waiverSeq.current) setWaiverLoading(false);
    }
  }, [month, denied]);

  const openRevisions = useCallback(async () => {
    const seq = ++revisionsSeq.current;
    setRevisionsOpen(true);
    setRevisionsLoading(true);
    setRevisionsError('');
    try {
      const res = await result(apiAny.GET('/api/v1/payroll/closing/revisions', { params: { query: { month } }, cache: 'no-store' })) as { items?: RevisionEntry[] };
      if (seq !== revisionsSeq.current) return;
      setRevisions(Array.isArray(res?.items) ? res.items : []);
    } catch (err) {
      if (seq !== revisionsSeq.current) return;
      if (err instanceof ApiError && [401, 403].includes(err.status)) {
        denied(err);
        return;
      }
      setRevisions([]);
      setRevisionsError(err instanceof Error ? err.message : '加载修改记录失败，请重试');
    } finally {
      if (seq === revisionsSeq.current) setRevisionsLoading(false);
    }
  }, [month, denied]);

  const ops = capabilities.operations;
  const allowed = (k: Action) => {
    if (k === 'collect') return ops?.['payroll.prepare_monthly_salary'] === true && ops?.['payroll.view_subsidy_ledgers'] === true;
    if (k === 'calculate') return ops?.['payroll.prepare_monthly_salary'] === true;
    if (k === 'waive') return ops?.['payroll.waive_monthly_income_tax'] === true;
    if (k === 'reopen') return data?.state === 'LOCKED' && data.active_version != null && ops?.['payroll.reopen_monthly_salary'] === true;
    return ops?.['payroll.prepare_monthly_salary'] === true || ops?.['payroll.lock_monthly_salary'] === true;
  };

  function choose(k: Action) {
    action.reset();
    form.resetFields();
    if (k === 'approval' && data?.linked_approval_ref) form.setFieldsValue({ approval: data.linked_approval_ref });
    if (k === 'waive') {
      form.setFieldsValue({ active: true });
      void loadWaiverCandidates('');
    }
    if (k === 'collect') {
      setAttestChecked(false);
      form.setFieldsValue({ training_ids: [], attest: false });
      void loadTrainingOptions();
    }
    setOp(k);
  }

  function submit(v: Fields) {
    if (!op || !data || !allowed(op)) return;
    if (op === 'collect' && (trainingLoading || Boolean(trainingError))) return;
    const mode = op;
    const status = data;
    const trainingIds = Array.isArray(v.training_ids) ? v.training_ids : [];
    void action.run(async idempotency_key => {
      const base = { month, expected_revision: status.revision, idempotency_key };
      if (mode === 'collect') return result(erpApi.POST('/api/v1/payroll/closing/collect', { body: { ...base, source_ref: v.ref!.trim(), training_payable_ids: trainingIds, attest_complete: true } }));
      if (mode === 'calculate') return result(erpApi.POST('/api/v1/payroll/closing/calculate', { body: base }));
      if (mode === 'waive') return result(erpApi.POST('/api/v1/payroll/closing/tax-waiver', { body: { ...base, person_id: v.person!, reason: v.reason!.trim(), authority_ref: v.ref!.trim(), active: v.active !== false } }));
      if (mode === 'reopen' && status.active_version != null) return result(erpApi.POST('/api/v1/payroll/closing/reopen', { body: { ...base, version: status.active_version, approval_ref: v.approval!.trim(), reason: v.reason!.trim() } }));
      if (mode === 'approval' && status.calculation_id) return result(erpApi.POST('/api/v1/payroll/closing/approval-link', { body: { ...base, approval_ref: v.approval!.trim(), reason: (v.reason ?? '').trim() } }));
      throw new Error('请先完成本月算薪核对，再关联飞书审批单');
    }, () => { setOp(undefined); query.reload(); });
  }

  const disabledReason = (k: Action): string | undefined => {
    if (!data) return undefined;
    if (k !== 'reopen' && data.state === 'LOCKED') return '本月薪资已归档锁定，如需调整请先点击「关联飞书更正审批开启重算」';
    if (k === 'approval' && !data.calculation_id) return '请先点击「执行算薪核对」完成算薪核对，再关联飞书审批单';
    return undefined;
  };

  const actionButtons = data ? (
    <Space wrap>
      {(Object.keys(labels) as Action[]).filter(allowed).map(k => {
        const reason = disabledReason(k);
        const btn = (
          <Button
            key={k}
            type={k === 'calculate' || k === 'reopen' ? 'primary' : 'default'}
            disabled={Boolean(reason)}
            onClick={() => choose(k)}
          >
            {labels[k]}
          </Button>
        );
        return reason ? <Tooltip key={k} title={reason}><span>{btn}</span></Tooltip> : btn;
      })}
      <Button onClick={query.reload}>刷新</Button>
    </Space>
  ) : null;

  const versionTag = data?.active_version ? ` · 当前生效版本 V${data.active_version}` : '';
  const approvalTag = data?.linked_approval_ref ? ` · 飞书审批单 ${data.linked_approval_ref}` : '';

  return (
    <ScrollableListPage
      title="月薪核对归档"
      filters={
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12, width: '100%' }}>
          <Space wrap align="center">
            <Typography.Text type="secondary">工资归属月</Typography.Text>
            <DatePicker aria-label="工资归属月" picker="month" allowClear={false} value={dayjs(`${month}-01`)} onChange={v => v && onMonth(v.format('YYYY-MM'))} />
          </Space>
          {actionButtons}
        </div>
      }
    >
      {denial || query.error || !data ? (
        <ResourceState error={denial || query.error} reload={() => { setDenial(undefined); query.reload(); }} />
      ) : (
        <div className="erp-scroll-list-scroll-body">
          <Alert
            showIcon
            type={data.state === 'LOCKED' ? 'success' : 'info'}
            title={
              <Space wrap size={6}>
                <span>{`${month} · ${stateLabels[data.state] ?? data.state} · `}</span>
                <Button type="link" size="small" style={{ padding: 0, height: 'auto' }} onClick={() => void openRevisions()}>
                  {`修改次数 ${data.revision}`}
                </Button>
                <span>{`${versionTag}${approvalTag}`}</span>
              </Space>
            }
            description={
              data.digest ? (
                <Space wrap size={6}>
                  <Tooltip title="本次算薪结果的唯一防篡改校验指纹，用于确认系统算薪结果与飞书审批单金额完全一致">
                    <Typography.Text type="secondary" style={{ textDecoration: 'underline dotted', cursor: 'help' }}>
                      核对码（防篡改指纹）
                    </Typography.Text>
                  </Tooltip>
                  <Typography.Text copyable style={{ overflowWrap: 'anywhere' }}>{data.digest}</Typography.Text>
                </Space>
              ) : undefined
            }
          />
          <Table
            rowKey="id"
            size="small"
            pagination={false}
            dataSource={data.history}
            locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本月暂无版本记录" /> }}
            columns={[
              { title: '版本号', dataIndex: 'version', width: 90, render: v => `V${v}` },
              { title: '状态', dataIndex: 'mode', width: 110, render: (mode, row) => mode === 'CALCULATED_SNAPSHOT' ? (row.version === data.active_version ? '生效中' : '历史版本') : '已归档' },
              { title: '生成时间', dataIndex: 'locked_at', width: 180, render: v => formatDateTime(v) },
              { title: '审批单号或版本编号', dataIndex: 'approval_ref', width: 220 },
              {
                title: (
                  <Tooltip title="用于校验系统算薪结果与飞书审批单完全一致的唯一防篡改指纹">
                    <span>核对码</span>
                  </Tooltip>
                ),
                dataIndex: 'digest',
                ellipsis: true,
              },
            ]}
          />
          {data.notices.map(n => <ClosingNotice key={n.id} notice={n} month={month} revision={data.revision} reload={query.reload} onDenied={denied} />)}
          {!op && action.error && <Alert type="error" showIcon title={action.error.message} />}
          {op && (
            <Modal
              open
              width={640}
              title={labels[op]}
              onCancel={() => { if (!action.pending) setOp(undefined); }}
              okText="确认提交"
              cancelText="取消"
              confirmLoading={action.pending}
              okButtonProps={{ disabled: op === 'collect' && (!attestChecked || trainingLoading || Boolean(trainingError)) }}
              styles={{ body: { maxHeight: '72vh', overflowY: 'auto' } }}
              onOk={() => form.submit()}
            >
              <Typography.Paragraph>
                工资归属月 {month}，当前修改次数 {data.revision}。
                {op === 'approval'
                  ? '审批中或驳回时可直接修改后重新算薪核对。'
                  : op === 'reopen'
                    ? '请提供已在飞书终审通过的薪资更正审批单号。开启重算后，原已归档版本仍会完整保留，待新版完成审批归档后生效为最新正式版本。'
                    : ''}
              </Typography.Paragraph>
              <Form layout="vertical" form={form} onFinish={submit} onValuesChange={action.reset} disabled={action.pending}>
                {op === 'approval' && (
                  <>
                    <Form.Item name="approval" label="飞书审批单号" rules={[{ required: true, whitespace: true, message: '请填写飞书审批单号' }]}>
                      <Input maxLength={128} placeholder="请输入飞书薪资审批单号，例如：2026120001" />
                    </Form.Item>
                    <Form.Item name="reason" label="版本备注（更正重算时选填）">
                      <Input.TextArea maxLength={500} placeholder="可选填本次审批送审说明" />
                    </Form.Item>
                  </>
                )}
                {op === 'reopen' && (
                  <>
                    <Form.Item name="approval" label="飞书更正审批单号" rules={[{ required: true, whitespace: true, message: '请填写飞书更正审批单号' }]}>
                      <Input maxLength={128} placeholder="请输入已终审通过的飞书更正审批单号" />
                    </Form.Item>
                    <Form.Item name="reason" label="更正原因" rules={[{ required: true, whitespace: true, message: '请填写更正原因' }]}>
                      <Input.TextArea maxLength={500} placeholder="请说明本次更正重算的原因" />
                    </Form.Item>
                  </>
                )}
                {(op === 'waive' || op === 'collect') && (
                  <Form.Item label="审批或依据编号" name="ref" rules={[{ required: true, whitespace: true, message: '请填写审批或依据编号' }]}>
                    <Input
                      maxLength={128}
                      placeholder={op === 'collect' ? '例如：2026-12月度补贴核对单 或 飞书审批单号' : '例如：个税免扣核准单号或财务依据编号'}
                    />
                  </Form.Item>
                )}
                {op === 'collect' && (
                  <>
                    <Form.Item
                      name="training_ids"
                      label="本月已确认培训补贴记录（请勾选需计入本月工资的记录）"
                      extra={
                        trainingError ? undefined : trainingOptions.length > 0 ? (
                          <Space size={8} style={{ marginTop: 4 }}>
                            <Button size="small" type="link" style={{ padding: 0 }} onClick={() => form.setFieldsValue({ training_ids: trainingOptions.map(t => t.payable_id) })}>
                              全选（{trainingOptions.length} 条）
                            </Button>
                            <Button size="small" type="link" style={{ padding: 0 }} onClick={() => form.setFieldsValue({ training_ids: [] })}>
                              清空
                            </Button>
                          </Space>
                        ) : '如本月无培训补贴应发记录，可直接保持不勾选并提交。'
                      }
                    >
                      {trainingLoading ? (
                        <Spin size="small" />
                      ) : trainingError ? (
                        <Alert
                          type="error"
                          showIcon
                          title={trainingError}
                          action={
                            <Button size="small" onClick={() => void loadTrainingOptions()}>
                              重新加载
                            </Button>
                          }
                        />
                      ) : trainingOptions.length === 0 ? (
                        <Typography.Text type="secondary">本月暂无可勾选的已确认培训补贴记录</Typography.Text>
                      ) : (
                        <Checkbox.Group style={{ display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 200, overflowY: 'auto', padding: 10, border: '1px solid var(--mmos-border)', borderRadius: 8 }}>
                          {trainingOptions.map(item => (
                            <Checkbox key={item.payable_id} value={item.payable_id}>
                              {item.name}{item.employee_no ? `（${item.employee_no}）` : ''} · {item.basis_label} · {item.days} 天 · {item.amount} 元
                            </Checkbox>
                          ))}
                        </Checkbox.Group>
                      )}
                    </Form.Item>
                    <Form.Item
                      name="attest"
                      label="核对确认"
                      required
                      valuePropName="checked"
                      rules={[{ validator: (_, v) => v ? Promise.resolve() : Promise.reject(new Error('请勾选确认已核对本月全部补贴与培训数据')) }]}
                    >
                      <Checkbox onChange={e => setAttestChecked(e.target.checked)}>我已核对本月全部补贴与培训数据（含 0 元项）</Checkbox>
                    </Form.Item>
                  </>
                )}
                {op === 'waive' && (
                  <>
                    <Form.Item name="person" label="员工（按姓名或工号搜索）" rules={[{ required: true, message: '请选择需要登记免扣个税的员工' }]}>
                      <Select
                        showSearch
                        allowClear
                        style={{ width: '100%' }}
                        loading={waiverLoading}
                        filterOption={(input, option) => String(option?.label ?? '').toLowerCase().includes(input.trim().toLowerCase())}
                        onSearch={kw => void loadWaiverCandidates(kw)}
                        placeholder="请输入姓名或员工编号搜索"
                        notFoundContent={waiverLoading ? '搜索中...' : waiverError || '未找到本月算薪名单内匹配员工'}
                        options={waiverCandidates.map(c => ({
                          value: c.person_id,
                          label: `${c.name}${c.employee_no ? `（${c.employee_no}）` : ''}${c.currently_waived ? ' · 已免扣' : ''}`,
                        }))}
                      />
                    </Form.Item>
                    <Form.Item name="active" label="免扣操作" required>
                      <Radio.Group>
                        <Radio value={true}>设为免扣个税</Radio>
                        <Radio value={false}>撤销免扣个税</Radio>
                      </Radio.Group>
                    </Form.Item>
                    <Form.Item name="reason" label="办理原因" rules={[{ required: true, whitespace: true, message: '请填写办理原因' }]}>
                      <Input.TextArea maxLength={500} placeholder="请说明登记或撤销免扣个税的具体原因" />
                    </Form.Item>
                  </>
                )}
              </Form>
              {action.error && <Alert type="error" showIcon title={action.error.message} />}
            </Modal>
          )}
          <Drawer
            open={revisionsOpen}
            size="large"
            destroyOnHidden
            title={`${month} 修改与操作记录（共 ${data.revision} 次修改）`}
            onClose={() => setRevisionsOpen(false)}
          >
            {revisionsError && (
              <Alert
                type="error"
                showIcon
                title={revisionsError}
                style={{ marginBottom: 12 }}
                action={<Button size="small" onClick={() => void openRevisions()}>重试</Button>}
              />
            )}
            <Table<RevisionEntry>
              rowKey="id"
              size="small"
              loading={revisionsLoading}
              dataSource={revisions}
              pagination={{ pageSize: 20, showSizeChanger: false }}
              locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无修改记录" /> }}
              columns={[
                { title: '时间', dataIndex: 'created_at', width: 165, render: v => formatDateTime(v) },
                { title: '操作类型', dataIndex: 'action_label', width: 150 },
                { title: '操作人', dataIndex: 'actor_name', width: 110 },
                { title: '涉及员工', dataIndex: 'target', width: 140, render: v => v || '全月' },
                { title: '依据 / 说明', key: 'detail', render: (_, r) => [r.evidence_ref, r.reason].filter(Boolean).join(' · ') || '—' },
              ]}
            />
          </Drawer>
        </div>
      )}
    </ScrollableListPage>
  );
}

export default function ClosingPage({ capabilities }: { capabilities: Capabilities }) {
  const [m, setM] = useState(() => dayjs().subtract(1, 'month').format('YYYY-MM'));
  return <ClosingMonth key={`${m}:${JSON.stringify(capabilities.operations)}`} month={m} onMonth={setM} capabilities={capabilities} />;
}
