import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Col, Form, Input, Modal, Row, Select, Space, Typography } from 'antd';
import { DateInput, MonthInput } from '@mmos/ui';
import { createUuid } from '../../../shared/api/idempotencyKey';
import { ApiError } from '../../projects/api';
import {
  coverageApi,
  downloadChanges,
  type BillInput,
  type BillRow,
  type CoverageKind,
  type CoveragePersonOption,
  type Desk,
  type PersonRow,
  type TaskRow,
} from './coverageApi';

export type EditTarget =
  | { mode: 'profile' | 'request' | 'incident'; row: PersonRow }
  | { mode: 'submit' | 'evidence' | 'receipt'; row: TaskRow }
  | { mode: 'confirm'; row: BillRow }
  | { mode: 'bill' | 'export' | 'config' }
  | { mode: 'retry'; row: Desk['notices'][number] };

const titles: Record<EditTarget['mode'], string> = {
  profile: '维护公积金档案',
  incident: '补充责任险出险备注／附件',
  config: '配置月度办理与主体映射规则',
  request: '手动发起增减员',
  submit: '标记已提交办理',
  evidence: '上传办理回执',
  receipt: '录入回执结果',
  bill: '登记月度缴费／退费',
  confirm: '确认月度账单',
  export: '导出增减员名单',
  retry: '核实并重发通知',
};
const required = [{ required: true, message: '请填写此项' }];

type Data = {
  city: string;
  account: string;
  base: string;
  personal_rate: string;
  employer_rate: string;
  note: string;
  action: 'ADD' | 'STOP' | 'DEFER' | 'BACKPAY';
  event_on: string;
  fee_month: string;
  reason: string;
  outcome: 'SUCCESS' | 'FAILED';
  evidence_id: number;
  effective_on: string;
  entity_id: number;
  declared_premium: string;
  declared_refund: string;
  lines: BillInput['rows'];
  round?: 'EARLY_MONTH' | 'MID_MONTH' | 'MONTH';
  mode: 'MANUAL' | 'IMPORT';
  version_label: string;
  source_ref: string;
  billing_mode: 'FIXED' | 'ITEMIZED_ACTUAL';
  refund_mode: 'SAME_MONTH_ACTUAL' | 'NEXT_MONTH_CREDIT' | 'CALENDAR_PRORATA';
  refund_starts?: 'STOP_DAY' | 'DAY_AFTER_STOP';
  cutoff_day: string;
  warn_before_days: string;
  monthly_premium: string;
  include_plain_doc?: boolean;
  mappings: { source_key: string; entity_id: number }[];
};

function textField(name: string, label: string, mandatory = true, placeholder?: string) {
  return (
    <Form.Item key={name} name={name} label={label} rules={mandatory ? required : undefined}>
      <Input autoComplete="off" placeholder={placeholder} />
    </Form.Item>
  );
}

function sumCents(items: BillInput['rows'] | undefined, field: 'premium' | 'refund'): string {
  if (!Array.isArray(items)) return '0.00';
  let cents = 0;
  for (const row of items) {
    const val = Number.parseFloat(String(row?.[field] ?? '').trim());
    if (Number.isFinite(val) && val >= 0) {
      cents += Math.round(val * 100);
    }
  }
  return (cents / 100).toFixed(2);
}

export function CoverageEditor({
  target,
  kind,
  month,
  entities,
  allEntities,
  companies,
  ruleConfig,
  close,
  done,
  denied,
}: {
  target: EditTarget;
  kind: CoverageKind;
  month: string;
  entities: Desk['entities'];
  allEntities?: Desk['entities'];
  companies?: Desk['entities'];
  ruleConfig?: Record<string, unknown> | null;
  close: () => void;
  done: () => void;
  denied: (e: Error) => void;
}) {
  const [form] = Form.useForm<Data>();
  const filePicker = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState(createUuid);
  const [personOptions, setPersonOptions] = useState<CoveragePersonOption[]>([]);
  const [personLoading, setPersonLoading] = useState(false);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);

  const billMode = Form.useWatch('mode', form);
  const watchedLines = Form.useWatch('lines', form);
  const ok = Form.useWatch('outcome', form) !== 'FAILED';
  const billingMode = Form.useWatch('billing_mode', form);
  const refundMode = Form.useWatch('refund_mode', form);

  const loadPersonOptions = useCallback(
    async (keyword = '') => {
      if (target.mode !== 'bill') return;
      setPersonLoading(true);
      try {
        const res = await coverageApi.personOptions(kind, keyword);
        if (active.current) setPersonOptions(Array.isArray(res?.items) ? res.items : []);
      } catch {
        // Ignore transient search error
      } finally {
        if (active.current) setPersonLoading(false);
      }
    },
    [kind, target.mode],
  );

  useEffect(() => {
    if (target.mode !== 'bill') return;
    let cancelled = false;
    void coverageApi
      .personOptions(kind, '')
      .then(res => {
        if (!cancelled && Array.isArray(res?.items)) setPersonOptions(res.items);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [target.mode, kind]);

  useEffect(() => {
    if (target.mode !== 'bill' || billMode === 'IMPORT') return;
    const nextPremium = sumCents(watchedLines, 'premium');
    const nextRefund = sumCents(watchedLines, 'refund');
    const curPremium = form.getFieldValue('declared_premium');
    const curRefund = form.getFieldValue('declared_refund');
    if (curPremium !== nextPremium || curRefund !== nextRefund) {
      form.setFieldsValue({ declared_premium: nextPremium, declared_refund: nextRefund });
    }
  }, [target.mode, billMode, watchedLines, form]);

  const selectableEntities = allEntities && allEntities.length > 0 ? allEntities : entities;
  const selectEntity = (
    <Form.Item name="entity_id" label="公司主体" rules={required}>
      <Select
        placeholder="请选择公司主体"
        options={entities.map(e => ({ value: e.id, label: e.name }))}
      />
    </Form.Item>
  );

  const chooseFile = (accept: string, mandatory = true, buttonText = '选择本地文件') => (
    <Form.Item label="上传本地文件" required={mandatory}>
      <input
        ref={filePicker}
        hidden
        style={{ display: 'none' }}
        aria-label="选择本地文件"
        type="file"
        accept={accept}
        onChange={e => {
          const picked = e.target.files?.[0];
          e.target.value = '';
          setFile(picked);
          setKey(createUuid());
        }}
      />
      <Space wrap align="center">
        <Button onClick={() => filePicker.current?.click()}>{file ? '重新选择文件' : buttonText}</Button>
        <Typography.Text type="secondary">{file ? `已选：${file.name}` : '暂未选择文件'}</Typography.Text>
      </Space>
    </Form.Item>
  );

  async function save() {
    if (busy) return;
    let d: Data;
    try {
      d = await form.validateFields();
    } catch {
      return;
    }
    setBusy(true);
    setError('');
    try {
      switch (target.mode) {
        case 'profile':
          await coverageApi.profile(key, {
            kind,
            profile_id: target.row.id,
            expected_version: target.row.version,
            city: d.city,
            account: d.account,
            base: d.base,
            personal_rate: d.personal_rate,
            employer_rate: d.employer_rate,
            ...(d.note === (target.row.note ?? '') ? {} : { note: d.note ?? '' }),
          });
          break;
        case 'incident': {
          const body = { kind: 'LIABILITY' as const, profile_id: target.row.id, note: d.note.trim() };
          if (file) await coverageApi.incidentFile(key, body, file);
          else await coverageApi.incidentNote(key, body);
          break;
        }
        case 'config': {
          const source_entities = Object.fromEntries(
            (d.mappings ?? []).map(m => [m.source_key.trim(), Number(m.entity_id)]),
          );
          const change_columns: Record<string, string> = {
            employee_no: '员工编号',
            name: '姓名',
            entity_name: '参保主体',
            action: '办理类别',
            event_on: '变动日期',
            ...(d.include_plain_doc ? { document_number: '身份证件号' } : { document_tail: '证件尾号' }),
            ...(kind === 'LIABILITY' ? { position: '岗位', location: '工作地点' } : {}),
          };
          if (kind === 'LIABILITY' && d.refund_mode === 'CALENDAR_PRORATA' && d.billing_mode !== 'FIXED') {
            throw new Error('按日历天折算退费模式须采用固定月单价计费');
          }
          const preservedOptIn = Array.isArray(ruleConfig?.opt_in_person_ids)
            ? (ruleConfig.opt_in_person_ids as number[])
            : undefined;
          const preservedVariance =
            typeof ruleConfig?.variance_threshold === 'string' && ruleConfig.variance_threshold.trim()
              ? ruleConfig.variance_threshold.trim()
              : undefined;
          await coverageApi.config(key, {
            kind,
            effective_from_month: month,
            version_label: d.version_label.trim(),
            source_ref: d.source_ref.trim(),
            source_entities,
            change_columns,
            ...(preservedOptIn ? { opt_in_person_ids: preservedOptIn } : {}),
            ...(preservedVariance ? { variance_threshold: preservedVariance } : {}),
            ...(kind === 'LIABILITY'
              ? {
                  billing_mode: d.billing_mode,
                  refund_mode: d.refund_mode,
                  ...(d.refund_mode === 'CALENDAR_PRORATA'
                    ? { refund_starts: d.refund_starts ?? 'DAY_AFTER_STOP' }
                    : {}),
                  cutoff_day: Number(d.cutoff_day || 25),
                  warn_before_days: Number(d.warn_before_days || 3),
                  ...(d.monthly_premium ? { monthly_premium: d.monthly_premium.trim() } : {}),
                }
              : {}),
          });
          break;
        }
        case 'request':
          await coverageApi.request(key, {
            kind,
            profile_id: target.row.id,
            expected_version: target.row.version,
            action: d.action,
            event_on: d.event_on,
            fee_month: d.fee_month,
            reason: d.reason,
          });
          break;
        case 'submit':
          await coverageApi.submit(key, { kind, task_id: target.row.id, expected_version: target.row.version });
          break;
        case 'evidence':
          if (!file) throw new Error('请先选择办理回执。');
          await coverageApi.evidence(key, { kind, task_id: target.row.id, expected_version: target.row.version }, file);
          break;
        case 'receipt':
          await coverageApi.receipt(key, {
            kind,
            task_id: target.row.id,
            expected_version: target.row.version,
            evidence_id: d.evidence_id,
            success: ok,
            effective_on: ok ? d.effective_on : null,
            fee_month: ok ? d.fee_month : null,
          });
          break;
        case 'confirm':
          await coverageApi.billConfirm(key, {
            kind: 'LIABILITY',
            bill_id: target.row.id,
            expected_version: target.row.version,
          });
          break;
        case 'bill': {
          const input = {
            kind: 'LIABILITY' as const,
            entity_id: d.entity_id,
            month,
            declared_premium: d.declared_premium,
            declared_refund: d.declared_refund,
          };
          if (d.mode === 'IMPORT') {
            if (!file) throw new Error('请选择账单文件。');
            await coverageApi.billImport(key, input, file);
          } else {
            await coverageApi.billStage(key, { ...input, rows: d.lines });
          }
          break;
        }
        case 'export': {
          const r = await coverageApi.export(key, {
            kind,
            month,
            entity_id: d.entity_id,
            round: d.round ?? null,
          });
          if (active.current) downloadChanges(kind, month, r.content);
          break;
        }
        case 'retry':
          await coverageApi.retry(key, {
            kind,
            notice_id: target.row.id,
            expected_attempts: target.row.attempts,
            verified_not_delivered: true,
          });
          break;
      }
      if (active.current) done();
    } catch (e) {
      if (!active.current) return;
      if (e instanceof ApiError && [401, 403].includes(e.status)) {
        denied(e);
        close();
      } else {
        setError(e instanceof Error ? e.message : '请求失败，请重试');
      }
    } finally {
      if (active.current) setBusy(false);
    }
  }

  const existingSourceMap =
    ruleConfig?.source_entities && typeof ruleConfig.source_entities === 'object'
      ? Object.entries(ruleConfig.source_entities as Record<string, number>).map(([source_key, entity_id]) => ({
          source_key,
          entity_id,
        }))
      : [];
  const defaultMappings =
    existingSourceMap.length > 0
      ? existingSourceMap
      : selectableEntities.map(e => ({ source_key: `payroll:${e.id}`, entity_id: e.id }));
  const sourceKeyHints = [
    ...(companies ?? []).map(c => ({ value: `company:${c.id}`, label: `组织公司：${c.name}` })),
    ...selectableEntities.map(e => ({ value: `payroll:${e.id}`, label: `发薪主体：${e.name}` })),
  ];
  const ruleChangeCols = ruleConfig?.change_columns as Record<string, string> | undefined;
  const defaultIncludePlainDoc = Boolean(ruleChangeCols?.document_number);

  const billPersonSelectOptions = useMemo(() => {
    const base = personOptions.map(p => ({
      value: p.employee_no,
      label: `${p.name}（${p.employee_no}）`,
    }));
    const existingNos = new Set(base.map(o => o.value));
    for (const row of watchedLines || []) {
      const no = row?.employee_no?.trim();
      if (no && !existingNos.has(no)) {
        existingNos.add(no);
        base.unshift({ value: no, label: no });
      }
    }
    return base;
  }, [personOptions, watchedLines]);

  const initial = {
    fee_month: month,
    outcome: 'SUCCESS' as const,
    mode: 'MANUAL' as const,
    entity_id: entities.length === 1 ? entities[0].id : undefined,
    declared_premium: '0.00',
    declared_refund: '0.00',
    lines: [{ employee_no: '', premium: '', refund: '0.00' }],
    version_label: String(ruleConfig?.version ?? `${month}-V1`),
    source_ref: String(ruleConfig?.source_ref ?? ''),
    billing_mode: (ruleConfig?.billing_mode as 'FIXED' | 'ITEMIZED_ACTUAL') ?? 'FIXED',
    refund_mode: (ruleConfig?.refund_mode as 'SAME_MONTH_ACTUAL' | 'NEXT_MONTH_CREDIT' | 'CALENDAR_PRORATA') ?? 'SAME_MONTH_ACTUAL',
    refund_starts: (ruleConfig?.refund_starts as 'STOP_DAY' | 'DAY_AFTER_STOP' | undefined) ?? 'DAY_AFTER_STOP',
    cutoff_day: String(ruleConfig?.cutoff_day ?? '25'),
    warn_before_days: String(ruleConfig?.warn_before_days ?? '3'),
    monthly_premium: String(ruleConfig?.monthly_premium ?? '35.00'),
    include_plain_doc: defaultIncludePlainDoc,
    mappings: defaultMappings,
    ...(target.mode === 'profile'
      ? {
          city: target.row.city,
          base: target.row.base,
          personal_rate: target.row.personal_rate,
          employer_rate: target.row.employer_rate,
          note: target.row.note ?? '',
        }
      : {}),
  };

  return (
    <Modal
      open
      centered
      width={target.mode === 'config' || target.mode === 'bill' ? 760 : 560}
      styles={{ body: { maxHeight: '66vh', overflowY: 'auto', paddingRight: 6 } }}
      title={titles[target.mode]}
      onCancel={() => !busy && close()}
      onOk={() => void save()}
      confirmLoading={busy}
      okText={target.mode === 'retry' ? '已核实未送达，重发' : '确认'}
    >
      {error && <Alert showIcon type="error" title={error} style={{ marginBottom: 12 }} />}
      <Form form={form} layout="vertical" initialValues={initial} onValuesChange={() => setKey(createUuid())}>
        {target.mode === 'profile' && (
          <>
            {textField('city', '缴存城市')}
            {textField('account', '完整缴存账号（加密保存）')}
            {textField('base', '缴存基数（元）')}
            {textField('personal_rate', '个人比例（%）')}
            {textField('employer_rate', '单位比例（%）')}
            {textField('note', '异地／代缴说明', false)}
          </>
        )}

        {target.mode === 'incident' && (
          <>
            <Alert
              type="info"
              showIcon
              title="人员基础信息只读自人事主库，此处仅追加出险补充备注或附件留痕。"
              style={{ marginBottom: 12 }}
            />
            <Form.Item name="note" label="出险补充备注" rules={required}>
              <Input.TextArea maxLength={500} rows={3} placeholder="请描述出险时间、地点及报案处理说明" />
            </Form.Item>
            {chooseFile('.pdf,.png,.jpeg,.jpg', false, '选择报案凭证')}
            <Typography.Text type="secondary">
              可选上传 PDF/PNG/JPEG 报案或理赔凭证（不超过 2MB，加密归档）。
            </Typography.Text>
          </>
        )}

        {target.mode === 'config' && (
          <>
            <Row gutter={12}>
              <Col xs={24} sm={12}>
                {textField('version_label', '规则版本号（生效后自动顺延后续月份）')}
              </Col>
              <Col xs={24} sm={12}>
                {textField('source_ref', '核定依据或制度编号', true, '例如：2026年参保规则审批单')}
              </Col>
            </Row>
            <Form.List name="mappings">
              {(fields, { add, remove }) => (
                <div style={{ marginBottom: 16 }}>
                  {fields.map(f => (
                    <Row key={f.key} gutter={12} align="bottom">
                      <Col xs={24} sm={10}>
                        <Form.Item name={[f.name, 'source_key']} label="来源主体" rules={required} style={{ marginBottom: 10 }}>
                          {sourceKeyHints.length > 0 ? (
                            <Select placeholder="请选择来源主体" options={sourceKeyHints} />
                          ) : (
                            <Input placeholder="请选择或填写来源主体" />
                          )}
                        </Form.Item>
                      </Col>
                      <Col xs={20} sm={10}>
                        <Form.Item name={[f.name, 'entity_id']} label="对应参保主体" rules={required} style={{ marginBottom: 10 }}>
                          <Select
                            placeholder="请选择参保主体"
                            options={selectableEntities.map(e => ({ value: e.id, label: e.name }))}
                          />
                        </Form.Item>
                      </Col>
                      <Col xs={4} sm={4}>
                        <Form.Item style={{ marginBottom: 10 }}>
                          <Button danger type="text" disabled={fields.length <= 1} onClick={() => remove(f.name)}>
                            移除
                          </Button>
                        </Form.Item>
                      </Col>
                    </Row>
                  ))}
                  <Button onClick={() => add({})}>添加主体映射</Button>
                </div>
              )}
            </Form.List>
            {kind === 'LIABILITY' && (
              <>
                <Row gutter={12}>
                  <Col xs={24} sm={12}>
                    <Form.Item name="billing_mode" label="计费模式" rules={required}>
                      <Select
                        options={[
                          { value: 'FIXED', label: '固定月单价' },
                          { value: 'ITEMIZED_ACTUAL', label: '按账单明细实缴' },
                        ]}
                      />
                    </Form.Item>
                  </Col>
                  <Col xs={24} sm={12}>
                    <Form.Item name="refund_mode" label="退费模式" rules={required}>
                      <Select
                        options={[
                          { value: 'SAME_MONTH_ACTUAL', label: '当月实退' },
                          { value: 'NEXT_MONTH_CREDIT', label: '次月抵扣' },
                          { value: 'CALENDAR_PRORATA', label: '按日历天折算', disabled: billingMode === 'ITEMIZED_ACTUAL' },
                        ]}
                      />
                    </Form.Item>
                  </Col>
                </Row>
                {refundMode === 'CALENDAR_PRORATA' && (
                  <Form.Item name="refund_starts" label="退保折算起算日" rules={required}>
                    <Select
                      options={[
                        { value: 'STOP_DAY', label: '停保当日即起算退费' },
                        { value: 'DAY_AFTER_STOP', label: '停保次日起算退费' },
                      ]}
                    />
                  </Form.Item>
                )}
                <Row gutter={12}>
                  <Col xs={24} sm={8}>
                    {textField('monthly_premium', '人均月保费（元）', false)}
                  </Col>
                  <Col xs={24} sm={8}>
                    {textField('cutoff_day', '月度账单截止日（1-31）')}
                  </Col>
                  <Col xs={24} sm={8}>
                    {textField('warn_before_days', '截止前预警天数')}
                  </Col>
                </Row>
              </>
            )}
            <Form.Item name="include_plain_doc" label="导出名单证件号脱敏设置" rules={[{ required: true, message: '请选择证件号导出方式' }]}>
              <Select
                options={[
                  { value: false, label: '默认仅导出证件尾号后 4 位（推荐）' },
                  { value: true, label: '导出完整身份证件号（仅限敏感导出权限并记审计）' },
                ]}
              />
            </Form.Item>
          </>
        )}

        {target.mode === 'request' && (
          <>
            <Form.Item name="action" label="办理类别" rules={required}>
              <Select
                placeholder="请选择办理类别"
                options={(kind === 'FUND' ? ['ADD', 'STOP', 'DEFER', 'BACKPAY'] : ['STOP']).map(v => ({
                  value: v,
                  label: ({ ADD: '增员', STOP: '封存／退保', DEFER: '暂缓待补缴', BACKPAY: '单月补缴' })[v],
                }))}
              />
            </Form.Item>
            <Form.Item name="event_on" label="变动日期" rules={required}>
              <DateInput style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="fee_month" label="费款月" rules={required}>
              <MonthInput allowClear={false} style={{ width: '100%' }} />
            </Form.Item>
            {textField('reason', '已核实的办理依据')}
          </>
        )}

        {target.mode === 'submit' && (
          <Typography.Paragraph>请在对外提交后登记。登记不会改变当前参保状态。</Typography.Paragraph>
        )}

        {target.mode === 'evidence' && (
          <>
            {chooseFile('.pdf,.png,.jpeg,.jpg', true, '选择办理回执')}
            <Typography.Text type="secondary">
              文件不超过 2MB。上传归档完成后，刷新列表即可录入结果。
            </Typography.Text>
          </>
        )}

        {target.mode === 'receipt' && (
          <>
            <Form.Item name="evidence_id" label="本次办理回执" rules={required}>
              <Select
                placeholder="请选择已归档回执"
                options={target.row.receipts
                  .filter(r => r.archive === 'READY' && !r.outcome && r.version === target.row.version)
                  .map((r, i) => ({ value: r.id, label: `回执凭证 ${i + 1}（已归档）` }))}
              />
            </Form.Item>
            <Form.Item name="outcome" label="回执结果">
              <Select
                options={[
                  { value: 'SUCCESS', label: '办理成功' },
                  { value: 'FAILED', label: '办理失败，不改在保状态' },
                ]}
              />
            </Form.Item>
            {ok && (
              <>
                <Form.Item name="effective_on" label="办理实际生效日" rules={required}>
                  <DateInput style={{ width: '100%' }} />
                </Form.Item>
                <Form.Item name="fee_month" label="回执费款月" rules={required}>
                  <MonthInput allowClear={false} style={{ width: '100%' }} />
                </Form.Item>
              </>
            )}
          </>
        )}

        {target.mode === 'confirm' && (
          <Typography.Paragraph>
            请先逐人核对明细。确认后，账单将计入该公司当月费用，不能再修改。
          </Typography.Paragraph>
        )}

        {target.mode === 'bill' && (
          <>
            {selectEntity}
            <Row gutter={12}>
              <Col xs={24} sm={12}>
                <Form.Item
                  name="declared_premium"
                  label="账单缴费合计（元）"
                  rules={required}
                  extra={billMode !== 'IMPORT' ? '根据下方人员缴费明细实时自动汇总' : undefined}
                >
                  <Input readOnly={billMode !== 'IMPORT'} autoComplete="off" />
                </Form.Item>
              </Col>
              <Col xs={24} sm={12}>
                <Form.Item
                  name="declared_refund"
                  label="账单退费合计（元）"
                  rules={required}
                  extra={billMode !== 'IMPORT' ? '根据下方人员退费明细实时自动汇总' : undefined}
                >
                  <Input readOnly={billMode !== 'IMPORT'} autoComplete="off" />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="mode" label="账单来源">
              <Select
                options={[
                  { value: 'MANUAL', label: '按人员手工登记' },
                  { value: 'IMPORT', label: '导入标准账单文件（Excel / CSV）' },
                ]}
              />
            </Form.Item>
            {billMode === 'IMPORT' ? (
              chooseFile('.xlsx,.csv', true, '选择标准账单文件')
            ) : (
              <Form.List name="lines">
                {(fields, { add, remove }) => (
                  <>
                    {fields.map(f => (
                      <Row key={f.key} gutter={8} align="bottom">
                        <Col xs={24} sm={10}>
                          <Form.Item name={[f.name, 'employee_no']} label="员工（姓名 / 工号）" rules={required} style={{ marginBottom: 10 }}>
                            <Select
                              showSearch
                              allowClear
                              filterOption={false}
                              loading={personLoading}
                              placeholder="输入姓名或工号搜索"
                              notFoundContent={personLoading ? '加载中...' : '未找到匹配员工'}
                              options={billPersonSelectOptions}
                              onSearch={kw => void loadPersonOptions(kw)}
                            />
                          </Form.Item>
                        </Col>
                        <Col xs={10} sm={5}>
                          <Form.Item name={[f.name, 'premium']} label="缴费（元）" rules={required} style={{ marginBottom: 10 }}>
                            <Input placeholder="0.00" autoComplete="off" />
                          </Form.Item>
                        </Col>
                        <Col xs={10} sm={5}>
                          <Form.Item name={[f.name, 'refund']} label="退费（元）" rules={required} style={{ marginBottom: 10 }}>
                            <Input placeholder="0.00" autoComplete="off" />
                          </Form.Item>
                        </Col>
                        <Col xs={4} sm={4}>
                          <Form.Item style={{ marginBottom: 10 }}>
                            <Button danger type="text" disabled={fields.length === 1} onClick={() => remove(f.name)}>
                              移除
                            </Button>
                          </Form.Item>
                        </Col>
                      </Row>
                    ))}
                    <Button onClick={() => add({ employee_no: '', premium: '', refund: '0.00' })}>添加人员</Button>
                  </>
                )}
              </Form.List>
            )}
          </>
        )}

        {target.mode === 'export' && (
          <>
            {selectEntity}
            {kind === 'FUND' && (
              <Form.Item name="round" label="办理轮次">
                <Select
                  allowClear
                  placeholder="全部轮次"
                  options={[
                    { value: 'MID_MONTH', label: '当月 15–20 日轮' },
                    { value: 'EARLY_MONTH', label: '月初轮' },
                  ]}
                />
              </Form.Item>
            )}
            <Typography.Text type="secondary">
              按标准模板导出增减员名单，系统将自动记录操作人、公司与月份审计日志。
            </Typography.Text>
          </>
        )}

        {target.mode === 'retry' && (
          <Alert type="warning" showIcon title="请先在飞书确认未收到原通知，避免重复发送。" />
        )}
      </Form>
    </Modal>
  );
}
