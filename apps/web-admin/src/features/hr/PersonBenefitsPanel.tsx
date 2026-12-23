import { useEffect, useRef, useState, type ReactNode } from 'react';
import { PersonnelAttachmentLink } from './PersonnelAttachmentLink';
import { Alert, Button, Descriptions, Space, Spin, Table, Tag, Typography } from 'antd';
import type { Schema } from '../projects/api';
import { hrApi } from './api';
import { personnelSourceValue } from './personnelSourceValues';
import { payrollApi, type PayrollPersonProfileSummaryOut } from '../payroll/api';
import { socialSecurityApi, type PersonSocialSecuritySummaryOut } from '../payroll/socialSecurityApi';
import { PayrollCardSwitchModal } from '../payroll/PayrollCardSwitchModal';
import {
  COST_SOURCE_LABELS,
  SALARY_LINE_LABELS,
  TAX_TYPE_LABELS,
  formatPayItem,
} from '../payroll/presentation';

const bankFields = [
  ['bank_name', '银行名称'], ['account_number', '银行卡号'], ['branch_name', '开户行信息'], ['attachment', '银行卡附件'],
] as const;
const benefitSections = [
  { title: '薪资档案', fields: [
    ['salary', '当前薪资', '薪资'], ['subsidy', '能力补贴', '能力补贴'], ['standby', '待岗补贴资格', '是否享受待岗补贴'],
  ] },
  { title: '社保与公积金', fields: [
    ['social_start', '社保购买开始日期', '社保购买开始日期'], ['social_end', '社保购买停止日期', '社保购买停止日期'],
    ['social_unit', '社保单位', '社保单位'], ['housing', '是否购买公积金', '是否购买公积金'],
  ] },
  { title: '实习生责任险', fields: [['insurance', '雇主责任险', '雇主责任险']] },
  { title: '岗位成本参考', fields: [['star_cost', '晨星计划结算岗位成本', '晨星计划结算岗位成本']] },
] as const;

type BankAccountView = {
  account_id?: number | null;
  bank_name?: string | null;
  account_number?: string | null;
  branch_name?: string | null;
  attachment?: string | null;
  attachment_url?: string | null;
  source?: string | null;
  state?: string | null;
  is_payroll_card?: boolean;
  reason?: string | null;
  source_records?: string[];
  source_details?: Schema['PersonBankAccountView']['source_details'];
};

const BANK_PLACEHOLDER_VALUES = new Set(['待接入', '待核对', '暂无', '暂无资料', '暂无附件', '—', '']);

function isRealBankValue(value: unknown): value is string {
  return typeof value === 'string' && value.trim() !== '' && !BANK_PLACEHOLDER_VALUES.has(value.trim());
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError')
    || (error instanceof Error && error.name === 'AbortError')
  );
}

function valueWithState(value: ReactNode, hasValue: boolean, emptyLabel: string) {
  return <Space size={6} wrap>
    {hasValue ? <span>{value}</span> : <Typography.Text type="secondary">—</Typography.Text>}
    <Tag color={hasValue ? 'green' : undefined}>{hasValue ? '已提供' : emptyLabel}</Tag>
  </Space>;
}

function collectSourceAttachments(account: BankAccountView): Schema['PersonSourceAttachmentView'][] {
  const seen = new Set<string>();
  const files: Schema['PersonSourceAttachmentView'][] = [];
  for (const source of account.source_details ?? []) {
    for (const file of source.attachments ?? []) {
      if (file.download_url && !seen.has(file.download_url)) {
        seen.add(file.download_url);
        files.push(file);
      }
    }
  }
  return files;
}

function formatBankSourceReference(reference: string): string {
  if (reference === 'feishu:unlinked-bank-attachments') {
    return '飞书人员主库 · 历史未关联附件';
  }
  const feishuMatch = /^feishu:[^:]+:(.+)$/.exec(reference);
  if (feishuMatch) {
    return `飞书人员主库 · ${feishuMatch[1]}`;
  }
  if (reference.startsWith('FEISHU_PERSONAL_APPROVAL:')) {
    return '飞书个人信息变更审批';
  }
  const intakeMatch = /^(?:ONBOARDING_MATERIAL:)?onboarding-material:(\d+)$/.exec(reference);
  if (intakeMatch) {
    return `入职资料 #${intakeMatch[1]}`;
  }
  return reference;
}

function BankAccountDescriptions({
  account,
  canReveal,
  revealedNumbers,
  loadingAccountId,
  onReveal,
  onHide,
}: {
  account: BankAccountView;
  canReveal?: boolean;
  revealedNumbers?: Record<number, string>;
  loadingAccountId?: number | null;
  onReveal?: (accountId: number) => void;
  onHide?: (accountId: number) => void;
}) {
  const sourceAttachments = collectSourceAttachments(account);
  const items: Array<{ key: string; label: string; children: ReactNode }> = bankFields.map(([key, label]) => {
    if (key === 'attachment') {
      if (account.attachment_url) {
        return {
          key,
          label,
          children: valueWithState(
            <Button type="link" href={account.attachment_url} target="_blank" rel="noopener noreferrer">
              查看银行卡附件
            </Button>,
            true,
            '暂无附件',
          ),
        };
      }
      if (sourceAttachments.length > 0) {
        return {
          key,
          label,
          children: valueWithState(
            <Space wrap>
              {sourceAttachments.map(file => (
                <PersonnelAttachmentLink key={file.download_url} file={file} />
              ))}
            </Space>,
            true,
            '暂无附件',
          ),
        };
      }
      const rawStatus = typeof account.attachment === 'string' ? account.attachment.trim() : '';
      const neutralLabel = rawStatus && rawStatus !== '待接入' && rawStatus !== '待核对' ? rawStatus : '暂无附件';
      return {
        key,
        label,
        children: valueWithState(null, false, neutralLabel),
      };
    }

    const rawValue = account[key];
    const hasReal = isRealBankValue(rawValue);
    if (key === 'account_number' && hasReal && canReveal && account.account_id != null && onReveal && onHide) {
      const accountId = account.account_id;
      const plain = revealedNumbers?.[accountId];
      return {
        key,
        label,
        children: <Space size={6} wrap>
          {plain ? (
            <Typography.Text copyable={{ text: plain }}>{plain}</Typography.Text>
          ) : (
            <span>{rawValue}</span>
          )}
          <Tag color="green">已提供</Tag>
          {plain ? (
            <Button key="hide" type="link" size="small" autoInsertSpace={false} onClick={() => onHide(accountId)}>
              隐藏
            </Button>
          ) : (
            <Button
              key="reveal"
              type="link"
              size="small"
              disabled={loadingAccountId === accountId}
              onClick={() => onReveal(accountId)}
            >
              {loadingAccountId === accountId ? '加载中...' : '查看完整卡号'}
            </Button>
          )}
        </Space>,
      };
    }

    const emptyLabel = typeof rawValue === 'string' && rawValue.trim() ? rawValue.trim() : '待接入';
    return {
      key,
      label,
      children: valueWithState(hasReal ? rawValue : null, hasReal, emptyLabel),
    };
  });
  return <>
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 4 }} styles={{ label: { whiteSpace: 'nowrap' } }} items={items} />
    <Descriptions size="small" column={{ xs: 1, sm: 2 }} styles={{ label: { whiteSpace: 'nowrap' } }} items={[
      { key: 'state', label: '账户状态', children: account.state === 'VERIFIED' ? '已核实' : '待核对' },
      {
        key: 'source-records',
        label: '来源记录',
        children: account.source_records?.length
          ? account.source_records.map(formatBankSourceReference).join('、')
          : '暂无来源记录',
      },
    ]} />
    {!!account.source_details?.length && <details>
      <summary>账户来源明细</summary>
      {account.source_details.map((source, index) => <Descriptions key={source.reference} size="small"
        title={`来源 ${index + 1}（${formatBankSourceReference(source.reference)}）`}
        styles={{ label: { whiteSpace: 'nowrap' } }}
        column={{ xs: 1, sm: 3 }} items={[
          { key: 'bank', label: '银行名称', children: source.bank_name ?? '待核对' },
          { key: 'branch', label: '开户行', children: source.branch_name ?? '暂无' },
          { key: 'attachment', label: '附件', children: source.attachments?.length
            ? <Space wrap>{source.attachments.map(file => <PersonnelAttachmentLink key={file.download_url} file={file} />)}</Space>
            : source.has_attachment ? '来源有附件' : '暂无可见附件' },
        ]} />)}
    </details>}
  </>;
}

type BankRevealState = {
  scopeKey: string;
  numbers: Record<number, string>;
  loadingAccountId: number | null;
  error: string | null;
};

const EMPTY_BANK_REVEAL: BankRevealState = {
  scopeKey: '',
  numbers: {},
  loadingAccountId: null,
  error: null,
};

export function PersonBankPanel({
  active = true,
  data,
  personId,
  personName,
  canChangePayrollCard = false,
  canViewBankDetails = false,
  onCardSwitched,
}: {
  active?: boolean;
  data?: Schema['PersonBenefits'] | null;
  personId?: number;
  personName?: string;
  canChangePayrollCard?: boolean;
  canViewBankDetails?: boolean;
  onCardSwitched?: () => void;
}) {
  const [switchOpen, setSwitchOpen] = useState(false);
  const [payrollCardsState, setPayrollCardsState] = useState<{ personId: number; cards: BankAccountView[] } | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);

  const revealScopeKey = active && canViewBankDetails && personId != null ? String(personId) : '';
  const [prevRevealScope, setPrevRevealScope] = useState(revealScopeKey);
  const [revealState, setRevealState] = useState<BankRevealState>(EMPTY_BANK_REVEAL);
  const revealAbortRef = useRef<AbortController | null>(null);
  const revealSeqRef = useRef(0);

  if (prevRevealScope !== revealScopeKey) {
    setPrevRevealScope(revealScopeKey);
    setRevealState(EMPTY_BANK_REVEAL);
  }

  useEffect(() => {
    revealAbortRef.current?.abort();
    revealAbortRef.current = null;
    revealSeqRef.current += 1;
    return () => {
      revealAbortRef.current?.abort();
      revealAbortRef.current = null;
      revealSeqRef.current += 1;
    };
  }, [revealScopeKey]);

  const activeReveal = revealState.scopeKey === revealScopeKey ? revealState : EMPTY_BANK_REVEAL;

  const handleRevealCard = async (accountId: number) => {
    if (!revealScopeKey || personId == null) return;
    const currentScope = revealScopeKey;
    revealAbortRef.current?.abort();
    const controller = new AbortController();
    revealAbortRef.current = controller;
    const seq = revealSeqRef.current + 1;
    revealSeqRef.current = seq;
    setRevealState(prev => ({
      scopeKey: currentScope,
      numbers: prev.scopeKey === currentScope ? prev.numbers : {},
      loadingAccountId: accountId,
      error: null,
    }));
    try {
      const res = await hrApi.revealPersonBankAccount(personId, accountId, controller.signal);
      if (controller.signal.aborted || revealSeqRef.current !== seq) return;
      const plain = typeof res?.account_number === 'string' ? res.account_number.trim() : '';
      if (!plain) {
        setRevealState(prev => ({
          scopeKey: currentScope,
          numbers: prev.scopeKey === currentScope ? prev.numbers : {},
          loadingAccountId: null,
          error: '当前暂无可展示的完整银行卡号',
        }));
        return;
      }
      setRevealState(prev => ({
        scopeKey: currentScope,
        numbers: { ...(prev.scopeKey === currentScope ? prev.numbers : {}), [accountId]: plain },
        loadingAccountId: null,
        error: null,
      }));
    } catch (error) {
      if (controller.signal.aborted || revealSeqRef.current !== seq || isAbortError(error)) return;
      const message = error instanceof Error && error.message ? error.message : '无权查看完整银行卡号或读取失败';
      setRevealState(prev => ({
        scopeKey: currentScope,
        numbers: prev.scopeKey === currentScope ? prev.numbers : {},
        loadingAccountId: null,
        error: message,
      }));
    } finally {
      if (revealSeqRef.current === seq) {
        if (revealAbortRef.current === controller) revealAbortRef.current = null;
        setRevealState(prev =>
          prev.scopeKey === currentScope && prev.loadingAccountId === accountId
            ? { ...prev, loadingAccountId: null }
            : prev,
        );
      }
    }
  };

  const handleHideCard = (accountId: number) => {
    setRevealState(prev => {
      if (prev.scopeKey !== revealScopeKey) return EMPTY_BANK_REVEAL;
      const next = { ...prev.numbers };
      delete next[accountId];
      return { ...prev, numbers: next, error: null };
    });
  };

  const hasHrAccounts = Boolean(data?.bank_accounts?.length);
  const shouldFetchPayrollCards = canChangePayrollCard && personId != null && !hasHrAccounts;

  useEffect(() => {
    if (!shouldFetchPayrollCards || personId == null) return;
    const controller = new AbortController();
    payrollApi.bankCards(personId, controller.signal)
      .then(res => {
        setPayrollCardsState({
          personId,
          cards: res.cards.map(card => ({
            account_id: card.account_id,
            bank_name: card.bank_name,
            account_number: card.account_number_masked,
            branch_name: card.branch_name,
            attachment: '待接入',
            attachment_url: null,
            source: '结构化银行资料',
            state: card.state,
            is_payroll_card: card.is_payroll_card,
            reason: null,
            source_records: [],
            source_details: [],
          })),
        });
      })
      .catch(() => {
        if (!controller.signal.aborted) setPayrollCardsState({ personId, cards: [] });
      });
    return () => controller.abort();
  }, [shouldFetchPayrollCards, personId, refreshTick]);

  const fetchedCards = shouldFetchPayrollCards && payrollCardsState?.personId === personId
    ? payrollCardsState.cards
    : [];
  const accounts: BankAccountView[] = hasHrAccounts
    ? (data?.bank_accounts ?? [])
    : fetchedCards.length > 0
      ? fetchedCards
      : [data?.bank ?? {}];
  const sortedAccounts = [...accounts].sort((a, b) => Number(Boolean(b.is_payroll_card)) - Number(Boolean(a.is_payroll_card)));
  return <>
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      {canChangePayrollCard && personId != null && (
        <Space style={{ width: '100%', justifyContent: 'space-between' }}>
          <Typography.Text type="secondary">
            员工最多仅有一张唯一当前发薪卡（自动初始化按招商银行优先）。
          </Typography.Text>
          <Button type="primary" size="small" onClick={() => setSwitchOpen(true)}>
            变更发薪卡
          </Button>
        </Space>
      )}
      {activeReveal.error && (
        <Alert
          type="error"
          showIcon
          closable
          onClose={() => setRevealState(prev => (prev.scopeKey === revealScopeKey ? { ...prev, error: null } : prev))}
          title="无法查看完整银行卡号"
          description={activeReveal.error}
        />
      )}
      {sortedAccounts.map((account, index) => <section className="person-benefits__bank-account" key={account.account_id ?? index}>
        <Space size={8} style={{ marginBottom: 6 }}>
          <Typography.Text type="secondary">资料来源：{account.source ?? '待接入'}</Typography.Text>
          {account.is_payroll_card && <Tag color="blue">当前发薪卡</Tag>}
        </Space>
        <BankAccountDescriptions
          account={account}
          canReveal={Boolean(revealScopeKey)}
          revealedNumbers={activeReveal.numbers}
          loadingAccountId={activeReveal.loadingAccountId}
          onReveal={id => { void handleRevealCard(id); }}
          onHide={handleHideCard}
        />
        {account.reason && <Typography.Text type="warning">{account.reason}</Typography.Text>}
      </section>)}
    </Space>
    {canChangePayrollCard && personId != null && (
      <PayrollCardSwitchModal
        open={switchOpen}
        personId={personId}
        personName={personName}
        cards={sortedAccounts}
        entrypoint="PERSON_BANK_TAB"
        onClose={() => setSwitchOpen(false)}
        onSwitched={() => {
          setRefreshTick(value => value + 1);
          onCardSwitched?.();
        }}
      />
    )}
  </>;
}

export function PersonBenefitsPanel({
  data,
  source,
  personId,
  personSearchKey,
  canViewPayrollProfile = false,
  canViewLegacySalary = false,
  canViewSocialSecurity = false,
  navigate,
}: {
  data?: Schema['PersonBenefits'] | null;
  source?: Schema['PersonFeishuSource'] | null;
  personId?: number;
  personSearchKey?: string | null;
  canViewPayrollProfile?: boolean;
  canViewLegacySalary?: boolean;
  canViewSocialSecurity?: boolean;
  navigate?: (path: string) => void;
}) {
  const searchQuery = personSearchKey?.trim() ? `?search=${encodeURIComponent(personSearchKey.trim())}` : '';
  const profilesPath = `/payroll/profiles${searchQuery}`;
  const socialPath = `/payroll/social-security${searchQuery}`;
  const [payrollState, setPayrollState] = useState<{
    personId: number;
    status: 'loaded' | 'error';
    data: PayrollPersonProfileSummaryOut | null;
  } | null>(null);
  const [socialState, setSocialState] = useState<{
    personId: number;
    status: 'loaded' | 'error';
    data: PersonSocialSecuritySummaryOut | null;
    error: string | null;
  } | null>(null);

  useEffect(() => {
    if (!canViewPayrollProfile || personId == null) return;
    const controller = new AbortController();
    payrollApi.profileSummary(personId, controller.signal)
      .then(res => {
        if (!controller.signal.aborted) {
          setPayrollState({ personId, status: 'loaded', data: res });
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setPayrollState({ personId, status: 'error', data: null });
        }
      });
    return () => controller.abort();
  }, [canViewPayrollProfile, personId]);

  useEffect(() => {
    if (!canViewSocialSecurity || personId == null) return;
    const controller = new AbortController();
    socialSecurityApi.personSummary(personId, controller.signal)
      .then(res => {
        if (!controller.signal.aborted) {
          setSocialState({ personId, status: 'loaded', data: res, error: null });
        }
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          const msg = err instanceof Error && err.message ? err.message : '加载五险参保摘要失败';
          setSocialState({ personId, status: 'error', data: null, error: msg });
        }
      });
    return () => controller.abort();
  }, [canViewSocialSecurity, personId]);

  const hasSource = source?.state === 'AVAILABLE' || source?.state === 'STALE';
  const empty = '暂无资料';
  const payrollLoading =
    canViewPayrollProfile && personId != null && payrollState?.personId !== personId;
  const payrollError =
    canViewPayrollProfile &&
    payrollState != null &&
    payrollState.personId === personId &&
    payrollState.status === 'error';
  const activeSummary =
    canViewPayrollProfile &&
    payrollState != null &&
    payrollState.personId === personId &&
    payrollState.status === 'loaded'
      ? payrollState.data
      : null;
  const authoritative = activeSummary?.authorized && activeSummary.has_profile ? activeSummary.summary : null;
  const socialLoading =
    canViewSocialSecurity && personId != null && socialState?.personId !== personId;
  const socialError =
    canViewSocialSecurity &&
    socialState != null &&
    socialState.personId === personId &&
    socialState.status === 'error'
      ? socialState.error
      : null;
  const activeSocial =
    canViewSocialSecurity &&
    socialState != null &&
    socialState.personId === personId &&
    socialState.status === 'loaded'
      ? socialState.data
      : null;

  return <Space orientation="vertical" size={16} style={{ width: '100%' }}>
    {canViewPayrollProfile ? (
      payrollLoading ? (
        <Space size={8}>
          <Spin size="small" />
          <Typography.Text type="secondary">正在加载个人薪资档案…</Typography.Text>
        </Space>
      ) : payrollError ? (
        <Alert
          type="error"
          showIcon
          title="加载个人薪资档案失败"
          description="请稍后刷新页面或前往「个人薪资档案」核对。"
        />
      ) : authoritative ? (
        <Descriptions
          title={
            <Space>
              <span>个人薪资档案</span>
              <Tag color="green">薪资核算标准</Tag>
              {navigate && (
                <Button type="link" size="small" onClick={() => navigate(profilesPath)}>
                  前往个人薪资档案
                </Button>
              )}
            </Space>
          }
          bordered
          column={{ xs: 1, sm: 2, lg: 3 }}
          styles={{ label: { whiteSpace: 'nowrap' } }}
          items={[
            {
              key: 'entity',
              label: '发薪/报税主体',
              children: (
                <Space size={4}>
                  <span>{authoritative.payroll_entity_name}</span>
                  {!authoritative.payroll_entity_enabled && <Tag>历史主体已停用</Tag>}
                </Space>
              ),
            },
            {
              key: 'line',
              label: '薪资线路',
              children: <Tag color="blue">{SALARY_LINE_LABELS[authoritative.salary_line] ?? authoritative.salary_line}</Tag>,
            },
            {
              key: 'tax',
              label: '报税类型',
              children: TAX_TYPE_LABELS[authoritative.tax_type] ?? authoritative.tax_type,
            },
            { key: 'p', label: '基础底薪（P）', children: formatPayItem(authoritative.p_amount, authoritative.p_unit) },
            { key: 'a', label: '能力补贴（A）', children: formatPayItem(authoritative.a_amount, authoritative.a_unit) },
            { key: 'm', label: '管理补贴（M）', children: formatPayItem(authoritative.m_amount, authoritative.m_unit) },
            {
              key: 'probation',
              label: '试用期与预计转正',
              children: authoritative.is_probation
                ? `试用中（${(Number(authoritative.probation_ratio) * 100).toFixed(0)}%，预计转正 ${authoritative.probation_end_date ?? '未设'}）`
                : '非试用 / 已转正',
            },
            {
              key: 'retention',
              label: '稳岗补贴',
              children: authoritative.retention_subsidy_active
                ? <Tag color="green">生效中（{authoritative.retention_subsidy_amount} 元/月）</Tag>
                : '未生效',
            },
            {
              key: 'cost',
              label: '生效成本标签',
              children: (
                <Space size={4}>
                  <Tag color={authoritative.cost_source_mode === 'SPECIAL_PLAN' ? 'purple' : 'cyan'}>
                    {authoritative.effective_cost_label || '未定级'}
                  </Tag>
                  <Typography.Text type="secondary">
                    {COST_SOURCE_LABELS[authoritative.cost_source_mode] ?? ''}
                  </Typography.Text>
                </Space>
              ),
            },
          ]}
        />
      ) : activeSummary && !activeSummary.authorized ? (
        <Alert
          type="info"
          showIcon
          title="未授予该员工范围的薪资档案权限，薪资标准与敏感金额已隐藏。"
        />
      ) : (
        <Alert
          type="info"
          showIcon
          title="尚未建立个人薪资档案"
          description="请前往「薪资管理 → 个人薪资档案」完成建档后在此同步展示。"
          action={navigate && <Button size="small" onClick={() => navigate(profilesPath)}>前往建档</Button>}
        />
      )
    ) : (
      <Alert
        type="info"
        showIcon
        title="未授予独立薪资档案权限，薪资标准与敏感金额已隐藏。"
      />
    )}

    {canViewSocialSecurity && (
      socialLoading ? (
        <Space size={8}>
          <Spin size="small" />
          <Typography.Text type="secondary">正在加载社保（五险）参保档案…</Typography.Text>
        </Space>
      ) : socialError ? (
        <Alert
          type="error"
          showIcon
          title="加载社保（五险）档案失败"
          description={socialError}
        />
      ) : activeSocial?.has_profile && activeSocial.profile ? (
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Descriptions
            title={
              <Space>
                <span>社保（五险）</span>
                <Tag color="blue">{activeSocial.profile.status_label}</Tag>
                {navigate && (
                  <Button type="link" size="small" onClick={() => navigate(socialPath)}>
                    前往五险台账
                  </Button>
                )}
              </Space>
            }
            bordered
            column={{ xs: 1, sm: 2, lg: 3 }}
            styles={{ label: { whiteSpace: 'nowrap' } }}
            items={[
              { key: 'ss_entity', label: '参保主体', children: activeSocial.profile.payroll_entity_name },
              { key: 'ss_city', label: '参保城市', children: activeSocial.profile.city || '—' },
              { key: 'ss_agency', label: '经办机构', children: activeSocial.profile.agency || '—' },
              { key: 'ss_start', label: '参保起始月', children: activeSocial.profile.start_month || '—' },
              { key: 'ss_stop', label: '停保月份', children: activeSocial.profile.stop_month || '—' },
              { key: 'ss_base', label: '五险缴费基数', children: `¥${activeSocial.profile.contribution_base}` },
              { key: 'ss_id', label: '身份证号（脱敏）', children: activeSocial.profile.id_number_masked || '未登记' },
              { key: 'ss_note', label: '暂缓/代缴说明', children: activeSocial.profile.defer_or_proxy_note || '—' },
            ]}
          />
          {activeSocial.recent_summaries.length > 0 && (
            <Table
              size="small"
              rowKey={row => `${row.fee_month}-${row.payroll_entity_name}`}
              pagination={false}
              scroll={{ x: 880 }}
              dataSource={activeSocial.recent_summaries}
              columns={[
                { title: '费款所属月', dataIndex: 'fee_month', width: 110 },
                { title: '参保主体', dataIndex: 'payroll_entity_name', width: 140 },
                { title: '个人养老', dataIndex: 'personal_pension', align: 'right', render: (v: string) => `¥${v}` },
                { title: '个人医疗(含大额)', dataIndex: 'personal_medical', align: 'right', render: (v: string) => `¥${v}` },
                { title: '个人失业', dataIndex: 'personal_unemployment', align: 'right', render: (v: string) => `¥${v}` },
                { title: '个人合计', dataIndex: 'personal_total', align: 'right', render: (v: string) => <strong>¥{v}</strong> },
                { title: '公司合计', dataIndex: 'company_total', align: 'right', render: (v: string) => `¥${v}` },
                {
                  title: '对账状态',
                  dataIndex: 'reconciliation_status_label',
                  render: (label: string, row) => (
                    <Space size={4}>
                      <Tag color={row.reconciliation_status === 'ALERT' ? 'red' : 'green'}>{label}</Tag>
                      {row.has_backpay && <Tag color="orange">含补缴</Tag>}
                      {row.is_company_borne_overdue && <Tag color="purple">离职逾期公司承担</Tag>}
                    </Space>
                  ),
                },
              ]}
            />
          )}
        </Space>
      ) : (
        <Alert
          type="info"
          showIcon
          title="社保（五险）：尚未建立五险参保档案"
          description="请前往「薪资管理 → 社保五险管理」完成建档或两轮增员回执确认。"
          action={navigate && <Button size="small" onClick={() => navigate(socialPath)}>前往社保五险管理</Button>}
        />
      )
    )}

    {data?.benefits && (
      <>
        <Typography.Text type="secondary">资料来源：{hasSource ? '飞书人员主库' : '历史保障参考'}</Typography.Text>
        {source?.state === 'STALE' && <Tag color="orange">沿用最近成功的飞书资料</Tag>}
        {benefitSections.map(({ title, fields }) => {
          if (
            title === '薪资档案' &&
            ((!canViewPayrollProfile && !canViewLegacySalary) ||
              (canViewPayrollProfile &&
                (payrollLoading ||
                  payrollError ||
                  authoritative ||
                  (activeSummary != null && !activeSummary.authorized))))
          ) {
            return null;
          }
          return (
            <Descriptions key={title} title={title} bordered column={{ xs: 1, sm: 2, lg: 3 }}
              styles={{ label: { whiteSpace: 'nowrap' } }}
              items={fields.map(([key, label, sourceLabel]) => {
                const localValue = data?.benefits?.[key];
                const value = (localValue === '待接入或待核对' ? undefined : localValue) ?? personnelSourceValue(source, sourceLabel);
                return { key, label, children: valueWithState(value, Boolean(value), empty) };
              })} />
          );
        })}
      </>
    )}
  </Space>;
}
