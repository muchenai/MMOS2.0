import { useEffect, useState } from 'react';
import { Alert, Button, Card, Checkbox, Descriptions, Space, Typography } from 'antd';
import { ObjectDetailPage, PageState } from '@mmos/ui';
import type { components } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { spaLinkProps } from '../../shared/navigation/spaLink';
import { CliRequestError, cliFailureDetail, type CliFailureDetail } from './presentation';

type Plan = NonNullable<components['schemas']['CliEnvelope_dict_']['data']>;
const labels: Record<string, string> = {
  id: '对象 ID', version: '对象版本', action: '实际动作', decision: '审批决定',
  amount: '金额', cumulative_amount: '累计回款金额', actual_amount: '实际收入金额',
  income: '收入金额', expense: '支出金额', unit_price: '单价', quantity: '数量', tax_rate: '税率',
  evidence: '证据', members: '成员', downstream: '下游影响', creates: '将创建',
  name: '对象名称', status: '当前状态', from_status: '原状态', expires_at: '对象到期时间',
  flow_revision: '流程修订', result_reference: '结果关联', claims: '承接记录',
  to_status: '目标状态', reason: '原因', pm_id: '项目经理 ID', task_id: '审批任务 ID',
  project_id: '项目 ID', project_name: '项目名称', customer_id: '客户 ID',
  company_id: '公司主体 ID', bank_account_id: '银行账户 ID', batch_id: '批次 ID',
  person_id: '人员 ID', employee_no: '员工编号', department_id: '部门 ID', position_id: '岗位 ID',
  contract_id: '合同 ID', renewal_id: '续签 ID', role_id: '角色 ID', job_id: '任务 ID',
  month: '月份', effective_date: '生效日期', summary: '摘要', count: '数量统计',
  added: '新增项', removed: '移除项', target: '目标对象', items: '明细列表',
  purpose: '立项用途', member_count: '成员数', from_company_id: '原客户主体 ID',
  to_company_id: '新客户主体 ID', from_state: '原签单状态', signing_file_id: '签单文件 ID',
  from_result: '原试标结果', to_result: '新试标结果', pricing_method: '计价方式',
  direct: '是否直接生效', history_count: '涉及历史验收数', tax_basis: '含税口径',
  tax_amount: '税额', acceptance_ids: '验收单 ID 列表', item_count: '条目数',
  parent_id: '父项目 ID', application_id: '立项申请 ID', initiation_entry: '立项入口',
  scheduling_action: '调配动作', row_count: '明细行数', project_ids: '项目 ID 列表',
  person_ids: '人员 ID 列表', subject_id: '外部人员主体 ID', display_name: '显示姓名',
  apply: '是否落库生效', plan_id: '激励计划 ID', serial_number: '审批单号',
  date_from: '开始日期', date_to: '结束日期', preview_id: '预览批次 ID',
  changed_count: '受影响记录数', affected_report_count: '受影响周报数',
  change_id: '变更批次 ID', owner_pm_name: '责任 PM', valid_count: '有效行数',
  error_count: '异常行数', month_id: '月度出勤 ID', target_kind: '目标类型',
  target_id: '目标 ID', effective_id: '生效记录 ID', outcome: '裁决结论',
  note: '说明', line_id: '明细行 ID', target_subject_id: '目标外部人员 ID',
  confirmed: '是否确认', person_type: '人员类型', work_stage: '作业阶段',
  effective_from: '生效起始日', unit_rate: '外部单价', required_days: '月度折算天数',
  account_id: '银行账户 ID', entry_id: '日记账 ID', allocation_id: '关联分配 ID',
  transfer_id: '内部转账 ID', intent_id: '转账意向 ID', expense_id: '报销审批 ID',
  offset_id: '冲抵记录 ID', invoice_no: '发票号码', issued_on: '开票日期',
  invoice_file_id: '发票文件 ID', opening_date: '期初日期', opening_amount: '期初金额',
  as_of_date: '核对截止日', actual_balance: '实际余额', evidence_reference: '依据说明',
  outgoing_entry_id: '转出流水 ID', incoming_entry_id: '转入流水 ID',
  target_account_id: '目标账户 ID', decision_count: '决策行数',
  business_date: '业务发生日期', payer: '收付款人', total_amount: '总金额',
  taxpayer_id: '纳税人识别号', short_name: '公司简称', full_name: '公司全称',
  payment_terms_days: '账期（天）', lines: '冲抵明细', replacement: '替代流水',
  project_type: '项目类型', enabled: '是否启用', kind: '策略类别', mode: '审批模式',
  location_id: '工作地点 ID', confirm_history: '确认历史影响', daily_rate: '日成本标准',
  daily_cost: '岗位日成本', group_count: '分组数', archive_id: '归档 ID',
  request_id: '招聘需求 ID', candidate_id: '候选人 ID', onboarding_id: '入职个案 ID',
  current_status: '当前状态', current_stage: '当前阶段', expected_version: '预期版本',
  expected_revision: '预期修订号', subsidy_days: '补贴天数', organization_id: '部门 ID',
  effective_to: '结束日期', cost_label: '成本标签', app_profile: '飞书应用配置',
  batch_key: '同步批次键', result: '办理结果', current_revision: '当前修订号',
  user_id: '登录账号 ID', source_id: '同步来源 ID', sync_config_id: '同步配置 ID',
  sync_enabled: '启用同步', person_count: '人员数', department_count: '部门数',
  instance_count: '审批实例数', config_id: '配置 ID', start_date: '起始日期',
  through_date: '截止日期', enabled_types: '启用的审批类型', outing_type: '外出类型',
  start_at: '开始时间', end_at: '结束时间', label: '成本标签', manager_id: '直属上级 ID',
  taxpayer_id_updated: '是否更新税号', bank_account_updated: '是否更新银行账号',
  account_number_updated: '是否更新账户号码',
  preview_token: '预览校验令牌', token_digest: '令牌摘要', inheritance_token: '继承校验令牌',
};

const LONG_TEXT_THRESHOLD = 120;
const TOKEN_COLLAPSE_THRESHOLD = 48;

function isTokenField(fieldKey?: string): boolean {
  return Boolean(fieldKey && (fieldKey === 'preview_token' || fieldKey.endsWith('_token')));
}

function summarizeLongText(text: string, token: boolean): string {
  if (token && text.length > 64) {
    return `${text.slice(0, 32)}…${text.slice(-16)}`;
  }
  return `${text.slice(0, 88)}…`;
}

function CollapsibleFactText({ text, fieldKey }: { text: string; fieldKey?: string }) {
  const [expanded, setExpanded] = useState(false);
  const token = isTokenField(fieldKey);
  const shouldCollapse = text.length > LONG_TEXT_THRESHOLD || (token && text.length > TOKEN_COLLAPSE_THRESHOLD);

  if (!shouldCollapse) {
    return <span style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{text}</span>;
  }

  return (
    <div style={{ minWidth: 0, maxWidth: '100%' }}>
      <Space size={[8, 4]} wrap align="baseline">
        {!expanded && (
          token ? (
            <Typography.Text code style={{ overflowWrap: 'anywhere', wordBreak: 'break-word' }}>
              {summarizeLongText(text, true)}
            </Typography.Text>
          ) : (
            <span style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
              {summarizeLongText(text, false)}
            </span>
          )
        )}
        <Typography.Text type="secondary" style={{ fontSize: 12, whiteSpace: 'nowrap' }}>
          共 {text.length} 字符
        </Typography.Text>
        <Button
          type="link"
          size="small"
          aria-expanded={expanded}
          style={{ paddingInline: 0, height: 'auto' }}
          onClick={() => setExpanded(value => !value)}
        >
          {expanded ? '收起' : '展开'}
        </Button>
      </Space>
      {expanded && (
        <div
          style={{
            maxHeight: 240,
            overflowY: 'auto',
            marginTop: 6,
            padding: '8px 10px',
            borderRadius: 6,
            background: 'var(--mmos-subtle, #f5f5f5)',
            border: '1px solid var(--mmos-divider, #e5e7eb)',
            fontFamily: token ? 'monospace' : undefined,
            fontSize: token ? 12 : undefined,
            whiteSpace: 'pre-wrap',
            overflowWrap: 'anywhere',
            wordBreak: 'break-word',
          }}
        >
          {text}
        </div>
      )}
    </div>
  );
}

function Facts({ value, fieldKey }: { value: unknown; fieldKey?: string }) {
  if (value === null || value === undefined) return <span>—</span>;
  if (Array.isArray(value)) {
    if (value.length === 0) return <span>—</span>;
    const content = (
      <ul style={{ margin: 0, paddingLeft: 20 }}>
        {value.map((item, index) => <li key={index}><Facts value={item} /></li>)}
      </ul>
    );
    if (value.length > 5) {
      return (
        <div>
          <Typography.Text type="secondary">共 {value.length} 项</Typography.Text>
          <div style={{ maxHeight: 280, overflowY: 'auto', marginTop: 4 }}>{content}</div>
        </div>
      );
    }
    return content;
  }
  if (typeof value === 'object') return (
    <div style={{ overflowX: 'auto' }}>
      <Descriptions column={1} size="small" bordered items={Object.entries(value).map(([key, item]) => ({
        key, label: labels[key] ? `${labels[key]} (${key})` : key, children: <Facts value={item} fieldKey={key} />,
      }))} />
    </div>
  );
  return <CollapsibleFactText text={String(value)} fieldKey={fieldKey} />;
}
export function CliPlanPage(props: { planId: string; navigate?: (path: string) => void }) {
  return <CliPlanPageContent key={props.planId} {...props} />;
}
function CliPlanPageContent({ planId, navigate }: { planId: string; navigate?: (path: string) => void }) {
  const valid = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(planId);
  const [plan, setPlan] = useState<Plan>();
  const [error, setError] = useState<CliFailureDetail | null>(null);
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!valid) return;
    const controller = new AbortController();
    void erpApi.GET('/api/v1/assistant/plans/{plan_id}/confirmation', {
      params: { path: { plan_id: planId } }, signal: controller.signal,
    }).then(({ data, error: failure, response }) => {
      if (controller.signal.aborted) return;
      if (!response.ok || !data?.ok || !data.data) {
        const detail = cliFailureDetail(failure ?? data, response);
        throw new CliRequestError(detail.message, detail.requestId);
      }
      setPlan(data.data); setError(null); setChecked(false);
    }).catch(cause => {
      if (!controller.signal.aborted) {
        setError(cause instanceof CliRequestError
          ? { message: cause.message, requestId: cause.requestId }
          : { message: '请求未完成，请稍后重试' });
      }
    });
    return () => controller.abort();
  }, [planId, valid, retry]);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const expired = plan && (!Number.isFinite(Date.parse(String(plan.expires_at))) || Date.parse(String(plan.expires_at)) <= now);
  const pending = plan?.status === 'PENDING' && !expired && !error;
  async function confirm() {
    if (!pending || !checked || busy) return;
    setBusy(true);
    try {
      const { data, error: failure, response } = await erpApi.POST('/api/v1/assistant/plans/{plan_id}/confirmation', {
        params: { path: { plan_id: planId } }, body: {},
      });
      if (!response.ok || !data?.ok || !data.data) {
        const detail = cliFailureDetail(failure ?? data, response);
        throw new CliRequestError(detail.message, detail.requestId);
      }
      setPlan(data.data); setChecked(false);
    } catch (cause) {
      setError(cause instanceof CliRequestError
        ? { message: cause.message, requestId: cause.requestId }
        : { message: '请求未完成，请稍后重试' });
    }
    finally { setBusy(false); }
  }
  return <ObjectDetailPage
    title="CLI 计划确认"
    description="Session 确认；不证明真人在场"
    back={navigate ? { label: '返回我的账号', onClick: () => navigate('/account') } : undefined}
    actions={<Button {...spaLinkProps('/account', navigate)}>取消并返回我的账号</Button>}
  >
    <Card>
      <Space orientation="vertical" size={16} style={{ width: '100%', minWidth: 0 }}>
        {!valid ? <Alert type="error" title="计划链接无效，请从 CLI 重新获取。" /> : <>
          {error && <Alert
            type="error"
            title={error.message}
            description={error.requestId ? (
              <Typography.Text type="secondary" style={{ fontSize: 12, overflowWrap: 'anywhere' }}>
                请求编号：{error.requestId}
              </Typography.Text>
            ) : undefined}
            action={<Button disabled={busy} onClick={() => { setPlan(undefined); setError(null); setChecked(false); setRetry(value => value + 1); }}>重新读取</Button>}
          />}
          {!plan && !error && <PageState state="loading" />}
          {plan && <>
            <Descriptions column={{ xs: 1, md: 2 }} bordered items={[
              { key: 'command', label: '命令', children: String(plan.command_id) },
              { key: 'revision', label: '命令修订', children: String(plan.operation_revision) },
              { key: 'status', label: '计划状态', children: String(plan.status) },
              { key: 'expires', label: '到期时间（确认不续期）', children: formatDateTime(String(plan.expires_at)) },
            ]} />
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 320px), 1fr))', gap: 16, alignItems: 'start' }}>
            <section style={{ minWidth: 0 }} aria-label="规范参数"><Typography.Title level={5}>规范参数</Typography.Title><Facts value={plan.params} /></section>
            <section style={{ minWidth: 0 }} aria-label="关联事实"><Typography.Title level={5}>关联事实与证据</Typography.Title><Facts value={plan.bindings} /></section>
            <section style={{ minWidth: 0 }} aria-label="实际影响"><Typography.Title level={5}>实际影响</Typography.Title><Facts value={plan.impact} /></section>
            </div>
            <Alert type="info" title="确认后由 CLI 单独执行。AI 同时控制浏览器也可能完成 Session 确认。" description="取消时可直接离开此页，计划到期后失效。" />
            {expired && <Alert type="warning" title="计划已到期，请在 CLI 重新生成计划。" />}
            {plan.status === 'CONFIRMED' && !error && <Alert type="success" title="已确认，请返回 CLI 使用原计划和幂等键执行。" />}
            <Checkbox checked={checked} disabled={!pending || busy} onChange={event => setChecked(event.target.checked)}>我已核对以上对象、动作和实际影响</Checkbox>
            <Button aria-label="确认此计划" type="primary" loading={busy} disabled={!pending || !checked} onClick={() => void confirm()}>确认此计划</Button>
          </>}
        </>}
      </Space>
    </Card>
  </ObjectDetailPage>;
}
