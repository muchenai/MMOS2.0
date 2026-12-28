import { useCallback, useMemo, useState } from 'react';
import { ScrollableListPage } from '@mmos/ui';
import {
  Alert,
  Badge,
  Button,
  Card,
  Col,
  Collapse,
  DatePicker,
  Descriptions,
  Drawer,
  Input,
  Modal,
  Pagination,
  Row,
  Select,
  Space,
  Statistic,
  Switch,
  Table,
  Tag,
  Tooltip,
  Typography,
  Upload,
  message,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { EnumTag } from '../../shared/presentation/EnumTag';
import {
  attendanceFusionApi,
  type AttendanceFusionRowOut,
  type AttendancePrecheckIssueRow,
  type BaselineDiffRow,
  type FunctionalImportRowOut,
} from './attendanceFusionApi';

type WorkbenchTab = 'precheck' | 'baseline' | 'functional' | 'fusion';

const PAGE_SIZE = 20;

const CYCLE_STATUS_META: Record<string, { label: string; color: string }> = {
  COLLECTING: { label: '核对中', color: 'default' },
  EXCEPTIONS_PENDING: { label: '异常待处理', color: 'red' },
  CONFIRMING: { label: '确认复核中', color: 'processing' },
  SEALED: { label: '已锁定', color: 'green' },
};

function formatAttendanceDays(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '0';
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return num.toFixed(2).replace(/\.?0+$/, '') || '0';
}

function formatFixedAttendanceDays(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '0.00';
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return num.toFixed(2);
}

const SEVERITY_META: Record<string, { label: string; color: string }> = {
  BLOCKING: { label: '待处理错误', color: 'red' },
  WARNING: { label: '人工复核提醒', color: 'orange' },
  NORMAL: { label: '正常留痕', color: 'green' },
};

const LINE_META: Record<string, { label: string; color: string }> = {
  PROJECT: { label: '项目线', color: 'blue' },
  FUNCTIONAL: { label: '职能线', color: 'geekblue' },
  MIXED_MID_MONTH: { label: '月中跨线分段', color: 'purple' },
};

const DIFF_META: Record<string, { label: string; color: string }> = {
  ADDED: { label: '新增行', color: 'green' },
  MODIFIED: { label: '数值变动', color: 'orange' },
  REMOVED: { label: '删除行', color: 'red' },
  UNCHANGED: { label: '未变动', color: 'default' },
};

const RULE_OPTIONS = [
  { value: 'RULE_1', label: '规则1：模板表头' },
  { value: 'RULE_2', label: '规则2：工号姓名一致' },
  { value: 'RULE_3', label: '规则3：项目编号必填' },
  { value: 'RULE_4', label: '规则4：出勤与培训备注' },
  { value: 'RULE_5', label: '规则5：提成激励审批' },
  { value: 'RULE_6', label: '规则6：隐藏行列扫描' },
  { value: 'RULE_7', label: '规则7：空/符号工号反查' },
  { value: 'RULE_8', label: '规则8：同名多工号核验' },
  { value: 'TRAINING_SUBSIDY_CONFLICT', label: '培训补贴防重发拦截' },
  { value: 'PROBATION_STALLED', label: '到期转正审批卡滞预警' },
];

const RULE8_VERDICT_LABELS: Record<string, { label: string; color: string }> = {
  SAME_PERSON_ACTIVE_OK: { label: '同一人员且已用在职编号（正常不报警）', color: 'green' },
  SAME_PERSON_NON_ACTIVE_ERROR: { label: '同一人员但未使用在职编号（异常）', color: 'red' },
  SAME_PERSON_UNCONFIRMED_ERROR: { label: '身份证缺失无法确认（异常）', color: 'red' },
  SAME_PERSON_RESIGNED_MANUAL_REVIEW: { label: '同名历史均已离职，当前为最近生效编号（待人工核验）', color: 'orange' },
  DIFFERENT_ID_MANUAL_REVIEW: { label: '同名不同编号且身份证不同（转人工核验）', color: 'orange' },
};

const EMPLOYMENT_STATUS_LABELS: Record<string, string> = {
  EMPLOYED: '在职',
  LEFT: '已离职',
  LEAVING: '离职中',
  PENDING_ONBOARDING: '待入职',
  ONBOARDING: '入职中',
  RESIGNED: '已离职',
};

const ID_COMPARE_LABELS: Record<string, string> = {
  SAME_ID: '身份证号一致',
  DIFFERENT_ID: '身份证号不同',
  UNKNOWN_ID: '身份证号缺失待核',
};

const FEISHU_DAILY_STATUS_LABELS: Record<string, string> = {
  Normal: '正常打卡',
  NormalCheck: '正常打卡',
  Late: '迟到（不二次扣减）',
  SeriousLate: '严重迟到（不二次扣减）',
  Early: '早退（不二次扣减）',
  EarlyLeave: '早退（不二次扣减）',
  LeaveEarly: '早退（不二次扣减）',
  LateAndEarly: '迟到且早退（不二次扣减）',
  Lack: '缺卡（不二次扣减）',
  NotSigned: '未打卡',
  Unsigned: '未打卡',
  Todo: '待打卡',
  Leave: '请假',
  Trip: '出差',
  BusinessTrip: '出差',
  OnBusiness: '出差',
  OnDuty: '出勤',
  Out: '外出',
  Outside: '外勤打卡',
  NoNeedCheck: '免打卡/休息日',
  OffDuty: '休息日',
  Off: '休息日',
  Rest: '休息日',
  Holiday: '节假日',
  Overtime: '加班',
  Shift: '排班正常',
  Absent: '旷工',
  Invalid: '无效',
  NO_RECORD: '无打卡记录',
};

const FEISHU_CHECK_RESULT_LABELS: Record<string, string> = {
  Normal: '正常打卡',
  NormalCheck: '正常打卡',
  Late: '迟到',
  SeriousLate: '严重迟到',
  Early: '早退',
  EarlyLeave: '早退',
  LeaveEarly: '早退',
  LateAndEarly: '迟到且早退',
  Lack: '缺卡',
  NotSigned: '未打卡',
  Unsigned: '未打卡',
  Todo: '待打卡',
  Leave: '请假',
  Trip: '出差',
  BusinessTrip: '出差',
  OnBusiness: '出差',
  OnDuty: '出勤',
  Out: '外出',
  Outside: '外勤打卡',
  NoNeedCheck: '免打卡/休息日',
  OffDuty: '休息日',
  Off: '休息日',
  Rest: '休息日',
  Holiday: '节假日',
  Overtime: '加班',
  Shift: '排班正常',
  Absent: '旷工',
  Invalid: '无效',
  NO_RECORD: '无打卡记录',
};

function formatDailyCappedHours(raw: unknown): string | null {
  const normalized = typeof raw === 'string' ? raw.trim() : raw;
  if (normalized === undefined || normalized === null || normalized === '') return null;
  const num = Number(normalized);
  if (!Number.isFinite(num) || num < 0) return null;
  const capped = Math.min(num, 8);
  const rounded = Math.round(capped * 1000) / 1000;
  return `${String(rounded)} 小时`;
}

function translateFeishuCheckDetail(raw: unknown): string {
  const text = String(raw ?? '').trim();
  if (!text) return '—';
  if (FEISHU_CHECK_RESULT_LABELS[text]) return FEISHU_CHECK_RESULT_LABELS[text];
  const translated = text.replace(/\b([A-Za-z_]+)\b/g, token => FEISHU_CHECK_RESULT_LABELS[token] ?? token);
  return translated || '—';
}

const LEAVE_CATEGORY_LABELS: Record<string, string> = {
  annual: '年假',
  comp_off: '调休',
  sick: '病假',
  personal: '事假',
  statutory: '婚产丧假',
  other: '其他假',
};

function formatEmploymentStatus(val: unknown): string {
  const key = String(val ?? '').trim();
  if (!key) return '未标注';
  return EMPLOYMENT_STATUS_LABELS[key] ?? key;
}

function formatIdCompare(val: unknown): string {
  const key = String(val ?? '').trim();
  if (!key) return '—';
  return ID_COMPARE_LABELS[key] ?? key;
}

function defaultMonth(): string {
  if (typeof window !== 'undefined') {
    const param = new URLSearchParams(window.location.search).get('month')?.trim() ?? '';
    if (/^\d{4}-\d{2}$/.test(param)) {
      return param;
    }
  }
  return dayjs().subtract(1, 'month').format('YYYY-MM');
}

function triggerCsvDownload(filename: string, contentCsv: string) {
  const blob = new Blob([contentCsv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

export function AttendanceFusionPage({ navigate }: { navigate?: (path: string) => void }) {
  const [month, setMonth] = useState<string>(defaultMonth);
  const [tab, setTab] = useState<WorkbenchTab>('precheck');

  // Precheck filters
  const [ruleFilter, setRuleFilter] = useState<string>('');
  const [severityFilter, setSeverityFilter] = useState<string>('');
  const [scanLiveSheets, setScanLiveSheets] = useState<boolean>(true);
  const [collapsedRuleKeys, setCollapsedRuleKeys] = useState<string[]>([]);
  const [rule8Issue, setRule8Issue] = useState<AttendancePrecheckIssueRow | null>(null);
  const [resolveIssue, setResolveIssue] = useState<AttendancePrecheckIssueRow | null>(null);
  const [resolveNote, setResolveNote] = useState('');
  const [resolveError, setResolveError] = useState<string | null>(null);
  const [resolveSubmitting, setResolveSubmitting] = useState(false);

  // Baseline diff filters
  const [onlyChanged, setOnlyChanged] = useState<boolean>(false);

  // Fusion table filters
  const [searchInput, setSearchInput] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [salaryLineFilter, setSalaryLineFilter] = useState('');
  const [crossLineOnly, setCrossLineOnly] = useState(false);
  const [page, setPage] = useState(1);
  const [detailRow, setDetailRow] = useState<AttendanceFusionRowOut | null>(null);

  // Action busy & error state (never swallow errors silently)
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // Resigned Excel import modal
  const [importOpen, setImportOpen] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importNote, setImportNote] = useState('');
  const [importError, setImportError] = useState<string | null>(null);
  const [importSubmitting, setImportSubmitting] = useState(false);

  // Seal confirmation modal
  const [sealOpen, setSealOpen] = useState(false);
  const [sealNote, setSealNote] = useState('');
  const [sealError, setSealError] = useState<string | null>(null);
  const [sealSubmitting, setSealSubmitting] = useState(false);

  const overviewState = useResource(
    useCallback((signal: AbortSignal) => attendanceFusionApi.overview(month, signal), [month]),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );

  const precheckState = useResource(
    useCallback(
      (signal: AbortSignal) =>
        attendanceFusionApi.precheckIssues(
          month,
          { rule_code: ruleFilter || undefined, severity: severityFilter || undefined },
          signal,
        ),
      [month, ruleFilter, severityFilter],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );

  const diffState = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceFusionApi.baselineDiff(month, onlyChanged, signal),
      [month, onlyChanged],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );

  const functionalState = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceFusionApi.functionalImports(month, signal),
      [month],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );

  const fusionState = useResource(
    useCallback(
      (signal: AbortSignal) =>
        attendanceFusionApi.fusionRows(
          {
            month,
            search: appliedSearch || undefined,
            salary_line: salaryLineFilter || undefined,
            cross_line_only: crossLineOnly,
            offset: (page - 1) * PAGE_SIZE,
            limit: PAGE_SIZE,
          },
          signal,
        ),
      [month, appliedSearch, salaryLineFilter, crossLineOnly, page],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );

  const reloadAll = useCallback(() => {
    overviewState.reload();
    precheckState.reload();
    diffState.reload();
    functionalState.reload();
    fusionState.reload();
  }, [overviewState, precheckState, diffState, functionalState, fusionState]);

  const overview = overviewState.data;
  const canManage = Boolean(overview?.can_manage);
  const isSealed = overview?.status === 'SEALED';
  const hasFusionRows = (overview?.fusion_row_count ?? 0) > 0;
  const statusMeta = CYCLE_STATUS_META[overview?.status ?? 'COLLECTING'] ?? CYCLE_STATUS_META.COLLECTING;

  async function runAction(key: string, fn: () => Promise<void>, fallbackErr: string) {
    setActionBusy(key);
    setActionError(null);
    try {
      await fn();
    } catch (err) {
      const msg = errorMessage(err, fallbackErr);
      setActionError(msg);
      message.error(msg);
    } finally {
      setActionBusy(null);
    }
  }

  function resetResignedImport() {
    setImportOpen(false);
    setImportFile(null);
    setImportNote('');
    setImportError(null);
  }

  function handleMonthChange(val: Dayjs | null) {
    if (!val || importSubmitting) return;
    resetResignedImport();
    setActionError(null);
    setMonth(val.format('YYYY-MM'));
    setPage(1);
  }

  async function handleRunPrecheck() {
    await runAction(
      'precheck',
      async () => {
        const res = await attendanceFusionApi.runPrecheck({
          month,
          scan_live_sheets: scanLiveSheets,
        });
        message.success(
          `已完成 ${month} 考勤核查：待处理错误 ${res.blocking_count} 条，提醒 ${res.warning_count} 条`,
        );
        reloadAll();
      },
      '执行考勤核查失败',
    );
  }

  async function handleSubmitResolveIssue() {
    if (!resolveIssue) return;
    const note = resolveNote.trim();
    if (!note) {
      setResolveError('请填写人工核验确认说明');
      return;
    }
    setResolveSubmitting(true);
    setResolveError(null);
    try {
      await attendanceFusionApi.resolvePrecheckIssue(resolveIssue.id, note);
      message.success('已完成该条异常的人工核验确认并记录审计日志');
      setResolveIssue(null);
      setResolveNote('');
      reloadAll();
    } catch (err) {
      const msg = errorMessage(err, '提交人工核验确认失败');
      setResolveError(msg);
      message.error(msg);
    } finally {
      setResolveSubmitting(false);
    }
  }

  async function handlePush(pushKind: 'PRECHECK_ISSUES' | 'PROBATION_WARNINGS') {
    await runAction(
      `push:${pushKind}`,
      async () => {
        const res = await attendanceFusionApi.pushIssues({
          month,
          push_kind: pushKind,
          target_role_name: '人事运营与薪酬部负责人',
          note: '',
        });
        if (res.status === 'SENT') {
          message.success(
            `已向「${res.target_role_name}」（${res.recipient_count} 人）推送 ${res.issue_count} 条记录`,
          );
        } else {
          const tip = res.failure_reason || '未找到可接收提醒的负责人账号';
          setActionError(tip);
          message.warning(tip);
        }
        overviewState.reload();
      },
      '推送异常提醒失败',
    );
  }

  async function handleFreezeBaseline() {
    await runAction(
      'freeze',
      async () => {
        const res = await attendanceFusionApi.freezeBaseline({ month, mode: 'MANUAL', note: '' });
        message.success(`已保存 ${month} 初版出勤快照（共记录 ${res.total_count} 行有效出勤）`);
        reloadAll();
      },
      '保存初版快照失败',
    );
  }

  async function handleExportVerification() {
    await runAction(
      'export-verify',
      async () => {
        const res = await attendanceFusionApi.exportVerificationSheet(month);
        triggerCsvDownload(res.filename, res.content_csv);
        message.success(
          `已导出 ${res.row_count} 行月度考勤核对表（审计编号 #${res.audit_log_id}，校验指纹 ${res.export_sha256.slice(0, 12)}…）`,
        );
      },
      '导出月度考勤核对表失败',
    );
  }

  async function handleRereadFunctional() {
    await runAction(
      'reread',
      async () => {
        const res = await attendanceFusionApi.rereadFunctional({ month, note: '' });
        message.success(
          `职能线飞书考勤重读完成（第 ${res.version} 版）：成功 ${res.matched_count} 人，失败 ${res.error_count} 人`,
        );
        reloadAll();
      },
      '重读职能线飞书考勤失败',
    );
  }

  async function handleSubmitResignedImport() {
    if (!importFile) {
      setImportError('请先选择要上传的 .xlsx 或 .csv 考勤文件');
      return;
    }
    setImportSubmitting(true);
    setImportError(null);
    try {
      const res = await attendanceFusionApi.importResignedAttendance(month, importFile, importNote);
      if (res.error_count > 0) {
        message.warning(
          `整批已拦截未入库（第 ${res.version} 版，发现 ${res.error_count} 条校验异常），请修正后重传`,
        );
      } else {
        message.success(`历史离职考勤补录成功（第 ${res.version} 版），共匹配 ${res.matched_count} 人`);
      }
      resetResignedImport();
      reloadAll();
    } catch (err) {
      setImportError(errorMessage(err, '导入历史离职考勤失败'));
    } finally {
      setImportSubmitting(false);
    }
  }

  async function handleBuildFusion() {
    await runAction(
      'build-fusion',
      async () => {
        const res = await attendanceFusionApi.buildFusion(month);
        message.success(`已生成 ${month} 月度考勤汇总表，共 ${res.fusion_row_count} 人`);
        setTab('fusion');
        reloadAll();
      },
      '生成考勤汇总失败',
    );
  }

  async function handleConfirmSeal() {
    setSealSubmitting(true);
    setSealError(null);
    try {
      const res = await attendanceFusionApi.sealCycle(month, overview?.version || undefined, sealNote);
      message.success(`已完成 ${month} 考勤封口，共产出 ${res.fusion_row_count} 条月度考勤汇总记录`);
      setSealOpen(false);
      setSealNote('');
      setTab('fusion');
      reloadAll();
    } catch (err) {
      setSealError(errorMessage(err, '考勤封口失败'));
    } finally {
      setSealSubmitting(false);
    }
  }

  async function handleExportFusion() {
    await runAction(
      'export-fusion',
      async () => {
        const res = await attendanceFusionApi.exportFusionCsv(month);
        triggerCsvDownload(res.filename, res.content_csv);
        message.success(
          `已导出 ${res.row_count} 条月度考勤汇总表（审计编号 #${res.audit_log_id}，校验指纹 ${res.export_sha256.slice(0, 12)}…）`,
        );
      },
      '导出月度考勤汇总表失败',
    );
  }

  const ruleGroups = useMemo(() => precheckState.data?.groups ?? [], [precheckState.data]);
  const activeRuleKeys = useMemo(
    () => ruleGroups.map(g => g.rule_code).filter(code => !collapsedRuleKeys.includes(code)),
    [ruleGroups, collapsedRuleKeys],
  );

  function renderIssueExtraColumn(issue: AttendancePrecheckIssueRow) {
    const det = (issue.details ?? {}) as Record<string, unknown>;
    if (issue.rule_code === 'RULE_1') {
      return (
        <Space orientation="vertical" size={2}>
          <span>单元格：{String(det.cell ?? issue.row_location ?? '—')}</span>
          <Typography.Text type="secondary">
            提交值：{String(det.submitted_value ?? '空')} ｜ 标准值：{String(det.standard_value ?? '—')}
          </Typography.Text>
        </Space>
      );
    }
    if (issue.rule_code === 'RULE_6') {
      return (
        <Space orientation="vertical" size={2}>
          <span>
            {String(det.spreadsheet_title ?? '飞书源表')} / {String(det.sheet_title ?? '工作表')}
          </span>
          <Tag color="red">
            {String(det.hidden_type ?? '隐藏区域')} · {String(det.location ?? issue.row_location)}
          </Tag>
        </Space>
      );
    }
    if (issue.rule_code === 'RULE_7') {
      const suggested = String(det.suggested_employee_no ?? '');
      return suggested ? (
        <Space size={4} wrap>
          <Tag color="blue">建议工号：{suggested}</Tag>
          <Typography.Text type="secondary">仅供人工补正，不自动回填</Typography.Text>
        </Space>
      ) : (
        <Tag color="orange">{String(det.verdict ?? '待人工核验')}</Tag>
      );
    }
    if (issue.rule_code === 'RULE_8') {
      const verdictKey = String(det.tri_state_verdict ?? '');
      const vm = RULE8_VERDICT_LABELS[verdictKey];
      return (
        <Space size={6} wrap>
          {vm && <Tag color={vm.color}>{vm.label}</Tag>}
          <Button type="link" size="small" onClick={() => setRule8Issue(issue)}>
            查看17项明细
          </Button>
        </Space>
      );
    }
    if (issue.rule_code === 'TRAINING_SUBSIDY_CONFLICT') {
      return (
        <Tag color="red">
          培训补贴 {String(det.subsidy_days ?? '—')} 天 / ¥{String(det.subsidy_amount ?? '—')}
        </Tag>
      );
    }
    if (issue.rule_code === 'PROBATION_STALLED') {
      return (
        <Space orientation="vertical" size={2}>
          <span>
            预计转正：{String(det.probation_end_date ?? '—')}（超期 {String(det.overdue_days ?? 0)} 天）
          </span>
          <Typography.Text type="secondary">
            卡滞节点：{String(det.stuck_node ?? '—')} ｜ 对应PM：{String(det.pm_name || '未指定')}
          </Typography.Text>
        </Space>
      );
    }
    return issue.summary;
  }

  function renderDiffCell(row: BaselineDiffRow, field: string, currentVal?: string) {
    const change = row.changed_fields.find(c => c.field === field);
    if (row.diff_status === 'ADDED') {
      return <Tag color="green">{currentVal || '—'}（新增）</Tag>;
    }
    if (row.diff_status === 'REMOVED') {
      const baseVal = row.baseline ? String((row.baseline as Record<string, unknown>)[field] ?? '—') : '—';
      return <Tag color="red">{baseVal}（已删除）</Tag>;
    }
    if (change) {
      return (
        <Space size={4} wrap>
          <Typography.Text delete type="secondary">{change.before || '空'}</Typography.Text>
          <span>→</span>
          <Tag color="orange">{change.after || '空'}</Tag>
        </Space>
      );
    }
    return currentVal || '—';
  }

  return (
    <>
      <ScrollableListPage
        title="月度考勤核对"
        activeKey={tab}
        onTabChange={key => setTab(key as WorkbenchTab)}
        tabs={[
          {
            key: 'precheck',
            label: (
              <Space size={6}>
                <span>考勤异常核查</span>
                {(overview?.blocking_issue_count ?? 0) > 0 && (
                  <Badge count={overview?.blocking_issue_count} size="small" />
                )}
              </Space>
            ),
          },
          {
            key: 'baseline',
            label: (
              <Space size={6}>
                <span>项目出勤核对</span>
                {(diffState.data?.added_count ?? 0) +
                  (diffState.data?.modified_count ?? 0) +
                  (diffState.data?.removed_count ?? 0) >
                  0 && (
                  <Tag color="orange" style={{ marginInlineEnd: 0 }}>
                    {(diffState.data?.added_count ?? 0) +
                      (diffState.data?.modified_count ?? 0) +
                      (diffState.data?.removed_count ?? 0)}{' '}
                    处变动
                  </Tag>
                )}
              </Space>
            ),
          },
          { key: 'functional', label: '飞书打卡与离职补录' },
          { key: 'fusion', label: '月度考勤汇总表' },
        ]}
        actions={
          <Space wrap>
            <Button onClick={reloadAll}>刷新</Button>
            {canManage && !isSealed && (
              <>
                <Button
                  type="primary"
                  loading={actionBusy === 'precheck'}
                  onClick={handleRunPrecheck}
                >
                  开始核查
                </Button>
                <Button
                  loading={actionBusy === 'freeze'}
                  onClick={handleFreezeBaseline}
                >
                  保存核对基准
                </Button>
                <Button
                  loading={actionBusy === 'build-fusion'}
                  onClick={handleBuildFusion}
                >
                  生成考勤汇总
                </Button>
                <Button
                  type="primary"
                  danger={(overview?.blocking_issue_count ?? 0) > 0}
                  onClick={() => {
                    setSealError(null);
                    setSealOpen(true);
                  }}
                >
                  确认锁定
                </Button>
              </>
            )}
          </Space>
        }
        filters={
          <Space wrap size={12}>
            <Space size={6}>
              <span>归属月份：</span>
              <DatePicker
                picker="month"
                allowClear={false}
                value={dayjs(month, 'YYYY-MM')}
                disabled={importSubmitting}
                onChange={handleMonthChange}
              />
            </Space>
            <Tag color={statusMeta.color}>{statusMeta.label}</Tag>
            {overview?.calendar_ready ? (
              <Tag color="cyan">应出勤 {formatAttendanceDays(overview.required_work_days)} 天</Tag>
            ) : (
              <Tag color="red">
                企业日历缺失 {overview?.calendar_missing_days?.length ?? 0} 天
              </Tag>
            )}

            {tab === 'precheck' && (
              <>
                <Select
                  allowClear
                  style={{ width: 200 }}
                  placeholder="按校验规则筛选"
                  value={ruleFilter || undefined}
                  onChange={val => setRuleFilter(val ?? '')}
                  options={RULE_OPTIONS}
                />
                <Select
                  allowClear
                  style={{ width: 140 }}
                  placeholder="按级别筛选"
                  value={severityFilter || undefined}
                  onChange={val => setSeverityFilter(val ?? '')}
                  options={[
                    { value: 'BLOCKING', label: '待处理错误' },
                    { value: 'WARNING', label: '人工复核提醒' },
                    { value: 'NORMAL', label: '正常留痕' },
                  ]}
                />
                {canManage && (
                  <>
                    <Space size={6}>
                      <span>扫描飞书源表表头与隐藏行列</span>
                      <Switch checked={scanLiveSheets} onChange={setScanLiveSheets} />
                    </Space>
                    <Button
                      loading={actionBusy === 'push:PRECHECK_ISSUES'}
                      onClick={() => handlePush('PRECHECK_ISSUES')}
                    >
                      推送异常给人事薪酬负责人
                    </Button>
                    <Button
                      loading={actionBusy === 'push:PROBATION_WARNINGS'}
                      onClick={() => handlePush('PROBATION_WARNINGS')}
                    >
                      推送转正卡滞提醒
                    </Button>
                  </>
                )}
              </>
            )}

            {tab === 'baseline' && (
              <>
                <Space size={6}>
                  <span>仅看变动行</span>
                  <Switch checked={onlyChanged} onChange={setOnlyChanged} />
                </Space>
                {canManage && (
                  <Button
                    loading={actionBusy === 'export-verify'}
                    onClick={handleExportVerification}
                  >
                    导出月度考勤核对表
                  </Button>
                )}
              </>
            )}

            {tab === 'functional' && canManage && !isSealed && (
              <>
                <Button
                  loading={actionBusy === 'reread'}
                  onClick={handleRereadFunctional}
                >
                  手动重读当月飞书考勤
                </Button>
                <Button
                  type="primary"
                  onClick={() => {
                    setImportError(null);
                    setImportOpen(true);
                  }}
                >
                  导入历史离职考勤表
                </Button>
              </>
            )}

            {tab === 'fusion' && (
              <>
                <Input.Search
                  allowClear
                  style={{ width: 210 }}
                  placeholder="姓名 / 工号 / 部门"
                  value={searchInput}
                  onChange={e => setSearchInput(e.target.value)}
                  onSearch={val => {
                    setAppliedSearch(val.trim());
                    setPage(1);
                  }}
                />
                <Select
                  allowClear
                  style={{ width: 150 }}
                  placeholder="薪资线路"
                  value={salaryLineFilter || undefined}
                  onChange={val => {
                    setSalaryLineFilter(val ?? '');
                    setPage(1);
                  }}
                  options={[
                    { value: 'PROJECT', label: '项目线' },
                    { value: 'FUNCTIONAL', label: '职能线' },
                    { value: 'MIXED_MID_MONTH', label: '月中跨线分段' },
                  ]}
                />
                <Space size={6}>
                  <span>仅看跨线保留奖励</span>
                  <Switch
                    checked={crossLineOnly}
                    onChange={val => {
                      setCrossLineOnly(val);
                      setPage(1);
                    }}
                  />
                </Space>
                <Tooltip
                  title={
                    !hasFusionRows
                      ? '当前月份尚未生成考勤汇总表，请先点击「生成考勤汇总」后再导出'
                      : undefined
                  }
                >
                  <Button
                    disabled={!hasFusionRows}
                    loading={actionBusy === 'export-fusion'}
                    onClick={handleExportFusion}
                  >
                    导出月度考勤汇总表
                  </Button>
                </Tooltip>
              </>
            )}
          </Space>
        }
        footer={
          tab === 'fusion' && fusionState.data ? (
            <Pagination
              current={page}
              pageSize={PAGE_SIZE}
              total={fusionState.data.total}
              showSizeChanger={false}
              showTotal={total => `共 ${total} 名员工考勤汇总记录`}
              onChange={setPage}
            />
          ) : null
        }
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {actionError && (
            <Alert
              type="error"
              showIcon
              closable
              onClose={() => setActionError(null)}
              title={actionError}
            />
          )}

          {overviewState.error && !overview && (
            <ResourceState error={overviewState.error} reload={overviewState.reload} />
          )}

          {overview && !overview.calendar_ready && (
            <Alert
              type="error"
              showIcon
              title={`当月（${month}）企业工作日历尚未配置完整，缺失 ${overview.calendar_missing_days.length} 天`}
              description="应出勤天数严格取自企业工作日历，请先前往「组织管理 → 公司工作日历」补齐当月工作日设置，否则无法生成考勤汇总与封口。"
              action={
                navigate ? (
                  <Button size="small" onClick={() => navigate('/company-calendar')}>
                    前往配置工作日历
                  </Button>
                ) : undefined
              }
            />
          )}

          {overview && (
            <Row gutter={[12, 12]}>
              <Col xs={12} md={6}>
                <Card size="small">
                  <Statistic
                    title="待处理错误（需先修复）"
                    value={overview.blocking_issue_count}
                    styles={{
                      content: {
                        color: overview.blocking_issue_count > 0 ? '#cf1322' : '#389e0d',
                      },
                    }}
                  />
                </Card>
              </Col>
              <Col xs={12} md={6}>
                <Card size="small">
                  <Statistic title="人工复核与转正预警" value={overview.warning_issue_count} />
                </Card>
              </Col>
              <Col xs={12} md={6}>
                <Card size="small">
                  <Statistic title="待审逾期修改" value={overview.pending_late_review_count} />
                </Card>
              </Col>
              <Col xs={12} md={6}>
                <Card size="small">
                  <Statistic title="考勤汇总人数" value={overview.fusion_row_count} />
                </Card>
              </Col>
            </Row>
          )}

          {/* Tab 1: 考勤异常核查 */}
          {tab === 'precheck' && (
            !precheckState.data ? (
              <ResourceState error={precheckState.error} reload={precheckState.reload} />
            ) : ruleGroups.length === 0 ? (
              overview && !overview.calendar_ready ? (
                <Alert
                  type="warning"
                  showIcon
                  title={`请先补齐 ${month} 企业工作日历后再执行核查与封口`}
                />
              ) : (
                <Alert
                  type={overview?.last_precheck_at ? 'success' : 'info'}
                  showIcon
                  title={
                    overview?.last_precheck_at
                      ? `${month} 考勤核查已通过，未发现待处理错误或复核提醒`
                      : `${month} 尚未核查本月考勤，请点击右上角「开始核查」`
                  }
                />
              )
            ) : (
              <Collapse
                activeKey={activeRuleKeys}
                onChange={keys => {
                  const openSet = new Set(Array.isArray(keys) ? keys.map(String) : [String(keys)]);
                  setCollapsedRuleKeys(
                    ruleGroups.map(g => g.rule_code).filter(code => !openSet.has(code)),
                  );
                }}
                items={ruleGroups.map(group => ({
                  key: group.rule_code,
                  label: (
                    <Space size={8} wrap>
                      <Typography.Text strong>{group.rule_label}</Typography.Text>
                      {group.blocking_count > 0 && (
                        <Tag color="red">待处理错误 {group.blocking_count}</Tag>
                      )}
                      {group.warning_count > 0 && (
                        <Tag color="orange">提醒 {group.warning_count}</Tag>
                      )}
                      {group.normal_count > 0 && (
                        <Tag color="green">正常留痕 {group.normal_count}</Tag>
                      )}
                    </Space>
                  ),
                  children: (
                    <Table<AttendancePrecheckIssueRow>
                      rowKey="id"
                      size="small"
                      bordered
                      pagination={false}
                      scroll={{ x: 1180 }}
                      dataSource={group.items}
                      columns={[
                        {
                          title: '级别',
                          dataIndex: 'severity',
                          width: 115,
                          render: (val: string, r) => {
                            if (r.is_resolved) {
                              return <Tag color="green">已人工核验</Tag>;
                            }
                            const m = SEVERITY_META[val] ?? { label: val, color: 'default' };
                            return <Tag color={m.color}>{m.label}</Tag>;
                          },
                        },
                        { title: '位置/行号', dataIndex: 'row_location', width: 100, render: v => v || '—' },
                        { title: '提报PM', dataIndex: 'owner_pm_name', width: 105, render: v => v || '—' },
                        { title: '员工编号', dataIndex: 'employee_no', width: 120, render: v => v || '—' },
                        { title: '提报姓名', dataIndex: 'employee_name', width: 105, render: v => v || '—' },
                        {
                          title: '项目信息',
                          key: 'project',
                          width: 170,
                          render: (_, r) => [r.project_code, r.project_name].filter(Boolean).join(' · ') || '—',
                        },
                        {
                          title: '关键明细与专项核验',
                          key: 'details',
                          render: (_, r) => (
                            <Space orientation="vertical" size={4}>
                              {renderIssueExtraColumn(r)}
                              {r.is_resolved && r.resolved_note && (
                                <Typography.Text type="secondary">
                                  核验说明：{r.resolved_note}
                                </Typography.Text>
                              )}
                            </Space>
                          ),
                        },
                        ...(canManage && !isSealed
                          ? [
                              {
                                title: '核验操作',
                                key: 'resolve_action',
                                width: 120,
                                render: (_: unknown, r: AttendancePrecheckIssueRow) =>
                                  !r.is_resolved && (r.severity === 'BLOCKING' || r.severity === 'WARNING') ? (
                                    <Button
                                      type="link"
                                      size="small"
                                      onClick={() => {
                                        setResolveIssue(r);
                                        setResolveNote('');
                                        setResolveError(null);
                                      }}
                                    >
                                      {r.severity === 'BLOCKING' ? '人工核验放行' : '确认已复核'}
                                    </Button>
                                  ) : (
                                    '—'
                                  ),
                              },
                            ]
                          : []),
                      ]}
                    />
                  ),
                }))}
              />
            )
          )}

          {/* Tab 2: 4-8日核对台与变动高亮 */}
          {tab === 'baseline' && (
            !diffState.data ? (
              <ResourceState error={diffState.error} reload={diffState.reload} />
            ) : (
              <Space orientation="vertical" size={12} style={{ width: '100%' }}>
                {!diffState.data.baseline_frozen ? (
                  isSealed ? (
                    <Alert
                      type="info"
                      showIcon
                      title="当前月份已锁定，未单独留存核对基准"
                      description="当前月度考勤已锁定封存，不再开放保存基准或修改操作；可直接在下方查看项目出勤明细，或点击「导出月度考勤核对表」存档备查。"
                    />
                  ) : (
                    <Alert
                      type="info"
                      showIcon
                      title="尚未保存当月核对基准"
                      description="可点击右上角「保存核对基准」，之后 PM 逾期修正审批通过后将自动在此处高亮新增行、删除行与变动单元格对比。"
                    />
                  )
                ) : (
                  <Alert
                    type="info"
                    showIcon
                    title={`${isSealed ? '当前月份已锁定 · ' : ''}已保存核对基准（新增 ${diffState.data.added_count} 行 · 数值变动 ${diffState.data.modified_count} 行 · 删除 ${diffState.data.removed_count} 行）`}
                    description={
                      isSealed
                        ? '当前月度考勤已锁定封存，下方仅展示核对基准与最终数据的对比记录，可点击「导出月度考勤核对表」存档备查。'
                        : '可点击「导出月度考勤核对表」导出后线下核对；PM 逾期修正继续走审批通过后生效。'
                    }
                  />
                )}

                {diffState.data.pending_late_changes.length > 0 && (
                  <Alert
                    type="warning"
                    showIcon
                    title={`当前有 ${diffState.data.pending_late_changes.length} 份 PM 逾期修正单待人事审批`}
                    action={
                      navigate ? (
                        <Button size="small" onClick={() => navigate('/output-attendance')}>
                          前往月度出勤审批
                        </Button>
                      ) : undefined
                    }
                  />
                )}

                <Table<BaselineDiffRow>
                  rowKey="key"
                  bordered
                  size="small"
                  loading={diffState.loading}
                  dataSource={diffState.data.items}
                  pagination={{ pageSize: 20, showTotal: t => `共 ${t} 行` }}
                  scroll={{ x: 1460 }}
                  locale={{ emptyText: '当月暂无 PM 有效出勤行' }}
                  columns={[
                    {
                      title: '变动状态',
                      dataIndex: 'diff_status',
                      width: 100,
                      render: (v: string) => {
                        const m = DIFF_META[v] ?? DIFF_META.UNCHANGED;
                        return <Tag color={m.color}>{m.label}</Tag>;
                      },
                    },
                    { title: '工号', dataIndex: 'employee_no', width: 175 },
                    { title: '姓名', dataIndex: 'person_name', width: 105 },
                    { title: '提报PM', dataIndex: 'owner_pm_name', width: 105 },
                    {
                      title: '项目',
                      key: 'project',
                      width: 180,
                      render: (_, r) => [r.project_code, r.project_name].filter(Boolean).join(' · ') || '—',
                    },
                    {
                      title: '出勤总天数（初版→新版）',
                      key: 'attendance_days',
                      width: 185,
                      render: (_, r) =>
                        renderDiffCell(
                          r,
                          'attendance_days',
                          r.current ? String((r.current as Record<string, unknown>).attendance_days ?? '') : '',
                        ),
                    },
                    {
                      title: '提成/绩效（初版→新版）',
                      key: 'performance_amount',
                      width: 185,
                      render: (_, r) =>
                        renderDiffCell(
                          r,
                          'performance_amount',
                          r.current ? String((r.current as Record<string, unknown>).performance_amount ?? '') : '',
                        ),
                    },
                    {
                      title: '额外发放（初版→新版）',
                      key: 'extra_amount',
                      width: 175,
                      render: (_, r) =>
                        renderDiffCell(
                          r,
                          'extra_amount',
                          r.current ? String((r.current as Record<string, unknown>).extra_amount ?? '') : '',
                        ),
                    },
                    {
                      title: '备注变化',
                      key: 'remarks',
                      width: 240,
                      render: (_, r) =>
                        renderDiffCell(
                          r,
                          'remarks',
                          r.current ? String((r.current as Record<string, unknown>).remarks ?? '') : '',
                        ),
                    },
                  ]}
                />
              </Space>
            )
          )}

          {/* Tab 3: 职能线考勤与离职补导 */}
          {tab === 'functional' && (
            !functionalState.data ? (
              <ResourceState error={functionalState.error} reload={functionalState.reload} />
            ) : (
              <Space orientation="vertical" size={12} style={{ width: '100%' }}>
                <Alert
                  type="info"
                  showIcon
                  title="飞书打卡与离职补录说明"
                  description="系统每月 3 日自动读取上月飞书考勤快照（支持在此手动重读保留版本）。工作日出勤取飞书原值（迟到、早退、缺卡不二次扣减）；加班按总时长 ÷ 8 折算天数并遵循「加班先补缺勤」规则；系统上线前已离职无法从接口拉取的人员，可通过「导入历史离职考勤表」补录。"
                />
                <Table<FunctionalImportRowOut>
                  rowKey="id"
                  bordered
                  size="small"
                  loading={functionalState.loading}
                  dataSource={functionalState.data.items}
                  pagination={false}
                  locale={{ emptyText: '当月暂无手动重读或离职补录记录' }}
                  expandable={{
                    rowExpandable: row => row.errors.length > 0,
                    expandedRowRender: row => (
                      <Table
                        size="small"
                        pagination={false}
                        rowKey={r =>
                          `${row.id}-${String(r.row_number ?? r.person_id ?? '')}-${String(r.employee_no ?? '')}-${String(r.reason ?? '')}`
                        }
                        dataSource={row.errors as Record<string, unknown>[]}
                        columns={[
                          { title: '行号/人员ID', key: 'loc', render: (_, r) => String(r.row_number ?? r.person_id ?? '—') },
                          { title: '员工编号', key: 'emp', render: (_, r) => String(r.employee_no ?? '—') },
                          { title: '姓名', key: 'name', render: (_, r) => String(r.name ?? '—') },
                          { title: '失败原因', key: 'reason', render: (_, r) => String(r.reason ?? '—') },
                        ]}
                      />
                    ),
                  }}
                  columns={[
                    {
                      title: '记录类型',
                      dataIndex: 'source_kind',
                      width: 150,
                      render: (v: string) =>
                        v === 'RESIGNED_EXCEL_IMPORT' ? (
                          <Tag color="purple">历史离职补录</Tag>
                        ) : (
                          <Tag color="blue">飞书手动重读</Tag>
                        ),
                    },
                    { title: '版本号', dataIndex: 'version', width: 85, render: (v: number) => `v${v}` },
                    { title: '文件/来源', dataIndex: 'filename', width: 220 },
                    { title: '总行数', dataIndex: 'row_count', width: 85 },
                    { title: '成功数', dataIndex: 'matched_count', width: 85 },
                    {
                      title: '失败数',
                      dataIndex: 'error_count',
                      width: 85,
                      render: (v: number) => (v > 0 ? <Tag color="red">{v}</Tag> : 0),
                    },
                    { title: '操作人', dataIndex: 'actor_name', width: 110, render: v => v || '—' },
                    { title: '备注', dataIndex: 'note' },
                    {
                      title: '操作时间',
                      dataIndex: 'created_at',
                      width: 165,
                      render: (v: string) => formatDateTime(v),
                    },
                  ]}
                />
              </Space>
            )
          )}

          {/* Tab 4: 双线融合标准底表 */}
          {tab === 'fusion' && (
            !fusionState.data ? (
              <ResourceState error={fusionState.error} reload={fusionState.reload} />
            ) : (
              <Table<AttendanceFusionRowOut>
                rowKey="person_id"
                bordered
                size="small"
                loading={fusionState.loading}
                dataSource={fusionState.data.items}
                pagination={false}
                scroll={{ x: 1520 }}
                locale={{ emptyText: '暂无考勤汇总记录，请先点击「生成考勤汇总」或「确认锁定」' }}
                columns={[
                  { title: '工号', dataIndex: 'employee_no', width: 135, fixed: 'left' },
                  {
                    title: '姓名',
                    dataIndex: 'person_name',
                    width: 96,
                    fixed: 'left',
                    render: (v: string, row) => (
                      <Typography.Link onClick={() => setDetailRow(row)}>{v}</Typography.Link>
                    ),
                  },
                  {
                    title: '在职状态',
                    dataIndex: 'employment_status',
                    width: 86,
                    render: (v: string) => (v ? <EnumTag domain="employment" value={v} /> : '—'),
                  },
                  {
                    title: '薪资线路',
                    dataIndex: 'salary_line',
                    width: 100,
                    render: (v: string) => {
                      const m = LINE_META[v] ?? { label: v, color: 'default' };
                      return <Tag color={m.color}>{m.label}</Tag>;
                    },
                  },
                  {
                    title: '应出勤',
                    dataIndex: 'required_work_days',
                    width: 74,
                    render: (v: string) => formatAttendanceDays(v),
                  },
                  {
                    title: '项目线出勤',
                    key: 'pm_days',
                    width: 115,
                    render: (_, r) =>
                      Number(r.discarded_project_attendance_days) > 0 ? (
                        <Space orientation="vertical" size={0}>
                          <Typography.Text delete type="secondary">
                            已剔除 {formatAttendanceDays(r.discarded_project_attendance_days)} 天
                          </Typography.Text>
                          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                            职能线仅认飞书考勤
                          </Typography.Text>
                        </Space>
                      ) : (
                        formatAttendanceDays(r.project_attendance_days)
                      ),
                  },
                  {
                    title: '飞书工作日',
                    dataIndex: 'feishu_workday_days',
                    width: 95,
                    render: (v: string) => formatFixedAttendanceDays(v),
                  },
                  {
                    title: '加班折算(天)',
                    key: 'ot_conv',
                    width: 115,
                    render: (_, r) =>
                      `${formatAttendanceDays(r.converted_overtime_days)} (${formatAttendanceDays(r.feishu_overtime_hours)}h)`,
                  },
                  {
                    title: '总出勤(天)',
                    dataIndex: 'total_attendance_days',
                    width: 92,
                    render: (v: string) => <Typography.Text strong>{formatAttendanceDays(v)}</Typography.Text>,
                  },
                  {
                    title: '有效加班(天)',
                    dataIndex: 'effective_overtime_days',
                    width: 100,
                    render: (v: string) => formatAttendanceDays(v),
                  },
                  {
                    title: (
                      <span style={{ whiteSpace: 'nowrap' }}>
                        请假原始天数(年/调/病/事/婚产丧)
                      </span>
                    ),
                    key: 'leaves',
                    width: 255,
                    render: (_, r) =>
                      `${formatAttendanceDays(r.leave_annual_days)} / ${formatAttendanceDays(r.leave_comp_off_days)} / ${formatAttendanceDays(r.leave_sick_days)} / ${formatAttendanceDays(r.leave_personal_days)} / ${formatAttendanceDays(r.leave_statutory_days)}`,
                  },
                  {
                    title: '合并提成 / 额外发放',
                    key: 'rewards',
                    width: 165,
                    render: (_, r) => (
                      <Space orientation="vertical" size={2}>
                        <span style={{ whiteSpace: 'nowrap' }}>提成 ¥{r.project_performance_amount}</span>
                        <span style={{ whiteSpace: 'nowrap' }}>额外 ¥{r.project_extra_amount}</span>
                        {r.cross_line_reward_retained && (
                          <Tag color="purple">跨线保留奖励</Tag>
                        )}
                      </Space>
                    ),
                  },
                  {
                    title: '操作',
                    key: 'actions',
                    width: 92,
                    fixed: 'right',
                    render: (_, row) => (
                      <Button type="link" size="small" onClick={() => setDetailRow(row)}>
                        查看明细
                      </Button>
                    ),
                  },
                ]}
              />
            )
          )}
        </Space>
      </ScrollableListPage>

      {/* 规则 8 17 项完整明细抽屉 */}
      <Drawer
        open={rule8Issue !== null}
        title="规则 8：同名多工号 17 项完整核验明细"
        size={680}
        onClose={() => setRule8Issue(null)}
        destroyOnHidden
      >
        {rule8Issue && (() => {
          const det = (rule8Issue.details ?? {}) as Record<string, unknown>;
          const peers = (Array.isArray(det.peer_records) ? det.peer_records : []) as Record<
            string,
            unknown
          >[];
          const verdict = RULE8_VERDICT_LABELS[String(det.tri_state_verdict ?? '')];
          return (
            <Space orientation="vertical" size={16} style={{ width: '100%' }}>
              <Alert
                type={rule8Issue.severity === 'NORMAL' ? 'success' : rule8Issue.severity === 'BLOCKING' ? 'error' : 'warning'}
                showIcon
                title={verdict?.label ?? rule8Issue.summary}
                description="系统严禁自动合并或修改人员主库记录，请核对下方 17 项完整明细后由人工处理。"
              />
              <Descriptions bordered size="small" column={2}>
                <Descriptions.Item label="1. 提报工号">{String(det.submitted_employee_no ?? '—')}</Descriptions.Item>
                <Descriptions.Item label="2. 提报姓名">{String(det.submitted_name ?? '—')}</Descriptions.Item>
                <Descriptions.Item label="3. 提报PM">{String(det.owner_pm_name ?? '—')}</Descriptions.Item>
                <Descriptions.Item label="4. 所在行号">{String(det.row_location ?? '—')}</Descriptions.Item>
                <Descriptions.Item label="5. 项目编号">{String(det.project_code || '—')}</Descriptions.Item>
                <Descriptions.Item label="6. 项目名称">{String(det.project_name || '—')}</Descriptions.Item>
                <Descriptions.Item label="7. 人员ID">{String(det.submitted_person_id ?? '—')}</Descriptions.Item>
                <Descriptions.Item label="8. 在职状态">
                  {formatEmploymentStatus(det.submitted_employment_status)}
                </Descriptions.Item>
                <Descriptions.Item label="9. 所属部门">{String(det.submitted_department || '—')}</Descriptions.Item>
                <Descriptions.Item label="10. 当前岗位">{String(det.submitted_position || '—')}</Descriptions.Item>
                <Descriptions.Item label="11. 入职日期">{String(det.submitted_hire_date || '—')}</Descriptions.Item>
                <Descriptions.Item label="12. 身份证（脱敏）">{String(det.submitted_id_masked || '未录入')}</Descriptions.Item>
                <Descriptions.Item label="13. 主库同名人数">{String(det.same_name_count ?? 0)}</Descriptions.Item>
                <Descriptions.Item label="14. 主库在职编号">
                  {Array.isArray(det.active_employee_nos) && det.active_employee_nos.length > 0
                    ? det.active_employee_nos.join('、')
                    : '无'}
                </Descriptions.Item>
                <Descriptions.Item label="15. 身份证比对结果">
                  {formatIdCompare(det.id_comparison_result)}
                </Descriptions.Item>
                <Descriptions.Item label="16. 三态核验结论">{verdict?.label ?? String(det.tri_state_verdict ?? '—')}</Descriptions.Item>
              </Descriptions>
              <Typography.Title level={5} style={{ margin: 0 }}>
                17. 主库其余同名工号对照
              </Typography.Title>
              <Table
                size="small"
                bordered
                pagination={false}
                rowKey={r => `${String(r.person_id ?? r.employee_no ?? '')}`}
                dataSource={peers}
                columns={[
                  { title: '工号', dataIndex: 'employee_no' },
                  {
                    title: '在职状态',
                    dataIndex: 'employment_status',
                    render: v => formatEmploymentStatus(v),
                  },
                  { title: '部门', dataIndex: 'department_name', render: v => String(v || '—') },
                  { title: '岗位', dataIndex: 'position_name', render: v => String(v || '—') },
                  { title: '身份证（脱敏）', dataIndex: 'id_number_masked', render: v => String(v || '未录入') },
                ]}
              />
            </Space>
          );
        })()}
      </Drawer>

      {/* 单人双线融合下钻抽屉 */}
      <Drawer
        open={detailRow !== null}
        title={detailRow ? `员工月度考勤明细 · ${detailRow.person_name}（${detailRow.employee_no || `ID:${detailRow.person_id}`}）` : ''}
        size={720}
        onClose={() => setDetailRow(null)}
        destroyOnHidden
      >
        {detailRow && (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="薪资线路">
                <Tag color={(LINE_META[detailRow.salary_line] ?? LINE_META.PROJECT).color}>
                  {(LINE_META[detailRow.salary_line] ?? LINE_META.PROJECT).label}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="应出勤天数">{formatAttendanceDays(detailRow.required_work_days)} 天</Descriptions.Item>
              <Descriptions.Item label="当月总出勤">{formatAttendanceDays(detailRow.total_attendance_days)} 天</Descriptions.Item>
              <Descriptions.Item label="有效加班（先补缺勤）">{formatAttendanceDays(detailRow.effective_overtime_days)} 天</Descriptions.Item>
              <Descriptions.Item label="项目线有效出勤">{formatAttendanceDays(detailRow.project_attendance_days)} 天</Descriptions.Item>
              <Descriptions.Item label="跨线剔除项目出勤">{formatAttendanceDays(detailRow.discarded_project_attendance_days)} 天</Descriptions.Item>
              <Descriptions.Item label="飞书工作日出勤">{formatFixedAttendanceDays(detailRow.feishu_workday_days)} 天</Descriptions.Item>
              <Descriptions.Item label="飞书加班折算">
                {formatAttendanceDays(detailRow.converted_overtime_days)} 天（{formatAttendanceDays(detailRow.feishu_overtime_hours)} 小时 ÷ 8）
              </Descriptions.Item>
              <Descriptions.Item label="合并项目提成">¥{detailRow.project_performance_amount}</Descriptions.Item>
              <Descriptions.Item label="合并额外发放">
                <Space size={6}>
                  <span>¥{detailRow.project_extra_amount}</span>
                  {detailRow.cross_line_reward_retained && <Tag color="purple">跨线保留奖励</Tag>}
                </Space>
              </Descriptions.Item>
            </Descriptions>

            {detailRow.line_segments.length > 0 && (
              <>
                <Typography.Title level={5} style={{ margin: 0 }}>当月线路分段明细</Typography.Title>
                <Table
                  size="small"
                  bordered
                  pagination={false}
                  rowKey={r => `${String(r.salary_line ?? '')}-${String(r.effective_from ?? '')}`}
                  dataSource={detailRow.line_segments as Record<string, unknown>[]}
                  columns={[
                    {
                      title: '薪资线路',
                      dataIndex: 'salary_line',
                      render: (v: string) => (LINE_META[v]?.label ?? v),
                    },
                    { title: '开始日期', dataIndex: 'effective_from' },
                    { title: '结束日期', dataIndex: 'effective_to' },
                    {
                      title: '分段出勤',
                      key: 'seg_days',
                      render: (_, r) =>
                        String(r.project_attendance_days ?? r.functional_workday_days ?? '整月归集'),
                    },
                  ]}
                />
              </>
            )}

            <Typography.Title level={5} style={{ margin: 0 }}>项目线提报来源明细</Typography.Title>
            <Table
              size="small"
              bordered
              pagination={false}
              rowKey={r =>
                `${String(r.owner_pm_name ?? '')}-${String(r.project_code ?? '')}-${String(r.project_name ?? '')}-${String(r.attendance_days ?? '')}`
              }
              dataSource={detailRow.project_details as Record<string, unknown>[]}
              locale={{ emptyText: '无项目线提报记录' }}
              columns={[
                { title: '提报PM', dataIndex: 'owner_pm_name' },
                { title: '项目编号', dataIndex: 'project_code' },
                { title: '项目名称', dataIndex: 'project_name' },
                { title: '出勤总天数', dataIndex: 'attendance_days' },
                { title: '提成/绩效', dataIndex: 'performance_amount' },
                { title: '额外发放', dataIndex: 'extra_amount' },
                { title: '备注', dataIndex: 'remarks' },
              ]}
            />

            {(() => {
              const fd = (detailRow.feishu_details ?? {}) as Record<string, unknown>;
              const dailyList = (Array.isArray(fd.daily) ? fd.daily : []) as Record<
                string,
                unknown
              >[];
              const overtimeList = (Array.isArray(fd.overtimes) ? fd.overtimes : []) as Record<
                string,
                unknown
              >[];
              const leaveList = (Array.isArray(fd.leaves) ? fd.leaves : []) as Record<
                string,
                unknown
              >[];
              return (
                <>
                  <Typography.Title level={5} style={{ margin: 0 }}>
                    飞书加班审批明细（{overtimeList.length} 条）
                  </Typography.Title>
                  <Table
                    size="small"
                    bordered
                    pagination={false}
                    rowKey={r =>
                      `${String(r.instance_code ?? '')}-${String(r.start_date ?? '')}-${String(r.hours ?? '')}`
                    }
                    dataSource={overtimeList}
                    locale={{ emptyText: '当月无已通过的飞书加班审批' }}
                    columns={[
                      { title: '审批单号', dataIndex: 'serial_number', render: v => String(v || '—') },
                      { title: '开始日期', dataIndex: 'start_date', render: v => String(v || '—') },
                      { title: '结束日期', dataIndex: 'end_date', render: v => String(v || '—') },
                      { title: '加班小时', dataIndex: 'hours', render: v => `${String(v ?? '0')} 小时` },
                      { title: '加班类型', dataIndex: 'overtime_type', render: v => String(v || '—') },
                      { title: '事由', dataIndex: 'reason', render: v => String(v || '—') },
                    ]}
                  />

                  <Typography.Title level={5} style={{ margin: 0 }}>
                    飞书请假分类明细（{leaveList.length} 条 · 原值保留不做工资换算）
                  </Typography.Title>
                  <Table
                    size="small"
                    bordered
                    pagination={false}
                    rowKey={r =>
                      `${String(r.instance_code ?? '')}-${String(r.start_date ?? '')}-${String(r.leave_type ?? '')}`
                    }
                    dataSource={leaveList}
                    locale={{ emptyText: '当月无已通过的飞书请假审批' }}
                    columns={[
                      { title: '审批单号', dataIndex: 'serial_number', render: v => String(v || '—') },
                      {
                        title: '分类',
                        dataIndex: 'category',
                        render: v => LEAVE_CATEGORY_LABELS[String(v ?? '')] ?? String(v || '其他假'),
                      },
                      { title: '假期类型', dataIndex: 'leave_type', render: v => String(v || '—') },
                      { title: '开始日期', dataIndex: 'start_date', render: v => String(v || '—') },
                      { title: '结束日期', dataIndex: 'end_date', render: v => String(v || '—') },
                      { title: '原始天数', dataIndex: 'days', render: v => `${String(v ?? '0')} 天` },
                    ]}
                  />

                  <Typography.Title level={5} style={{ margin: 0 }}>
                    飞书每日打卡明细（{dailyList.length} 条）
                  </Typography.Title>
                  <Table
                    size="small"
                    bordered
                    pagination={dailyList.length > 15 ? { pageSize: 15 } : false}
                    rowKey={r =>
                      `${String(r.date ?? r.day ?? '')}-${String(r.status ?? '')}`
                    }
                    dataSource={dailyList}
                    locale={{ emptyText: '暂无飞书每日打卡明细' }}
                    columns={[
                      {
                        title: '日期',
                        key: 'date',
                        render: (_, r) => String(r.date ?? r.day ?? '—'),
                      },
                      {
                        title: '打卡状态',
                        dataIndex: 'status',
                        render: v => {
                          const key = String(v ?? '');
                          return FEISHU_DAILY_STATUS_LABELS[key] ?? (key || '—');
                        },
                      },
                      {
                        title: '工时/备注',
                        key: 'detail',
                        render: (_, r) => {
                          const vals =
                            r.values && typeof r.values === 'object'
                              ? (r.values as Record<string, unknown>)
                              : {};
                          const formattedHours = formatDailyCappedHours(vals.hours);
                          if (formattedHours) {
                            return formattedHours;
                          }
                          const detailSource = [
                            vals.note,
                            vals.check_in_result,
                            vals.check_out_result,
                            r.remark,
                            r.check_in_result,
                            r.check_out_result,
                          ].find(item =>
                            typeof item === 'string'
                              ? item.trim() !== ''
                              : item !== undefined && item !== null,
                          );
                          return translateFeishuCheckDetail(detailSource);
                        },
                      },
                    ]}
                  />
                </>
              );
            })()}
          </Space>
        )}
      </Drawer>

      {/* 人工核验确认/放行预检异常弹窗 */}
      <Modal
        open={resolveIssue !== null}
        title={resolveIssue?.severity === 'WARNING' ? '确认已复核预检预警' : '人工核验确认预检异常'}
        okText={resolveIssue?.severity === 'WARNING' ? '确认已复核' : '确认核验放行'}
        cancelText="取消"
        confirmLoading={resolveSubmitting}
        onOk={handleSubmitResolveIssue}
        onCancel={() => {
          setResolveIssue(null);
          setResolveError(null);
        }}
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {resolveError && <Alert type="error" showIcon title={resolveError} />}
          {resolveIssue && (
            <Alert
              type="warning"
              showIcon
              title={`${resolveIssue.rule_label} · ${resolveIssue.employee_name || resolveIssue.row_location}`}
              description={
                resolveIssue.severity === 'WARNING'
                  ? `${resolveIssue.summary}（确认已复核仅标记当月预警已人工知悉并留存审计记录，绝不自动修改人员主库）`
                  : `${resolveIssue.summary}（人工核验放行仅解除当月错误提示并留存审计记录，绝不自动修改人员主库）`
              }
            />
          )}
          <Input.TextArea
            rows={3}
            placeholder="请填写人工核验依据与确认说明（必填，将记入薪资审计日志）"
            value={resolveNote}
            onChange={e => setResolveNote(e.target.value)}
          />
        </Space>
      </Modal>

      {/* 导入历史离职人员考勤表弹窗 */}
      <Modal
        open={importOpen}
        title={`导入 ${month} 历史离职人员飞书考勤表`}
        okText="开始校验并导入"
        cancelText="取消"
        width={560}
        confirmLoading={importSubmitting}
        onOk={handleSubmitResignedImport}
        okButtonProps={{ disabled: !importFile }}
        cancelButtonProps={{ disabled: importSubmitting }}
        onCancel={() => { if (!importSubmitting) resetResignedImport(); }}
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {importError && <Alert type="error" showIcon title={importError} />}
          <Alert
            type="info"
            showIcon
            title="支持 .xlsx / .csv 格式（工号与身份证严格按文本读取防精度截断）"
            description="表头需包含「员工编号」或「姓名」以及「工作日出勤天数」，可选包含「加班时长」「年假」「调休」「病假」「事假」「婚产丧假」。"
          />
          <Upload
            maxCount={1}
            disabled={importSubmitting}
            accept=".xlsx,.csv"
            beforeUpload={file => {
              setImportFile(file);
              setImportError(null);
              return false;
            }}
            onRemove={() => setImportFile(null)}
          >
            <Button>选择离职考勤文件（.xlsx / .csv）</Button>
          </Upload>
          <Input.TextArea
            rows={2}
            placeholder="选填：导入说明（如 上线前 11 月离职职能人员飞书后台导出补录）"
            disabled={importSubmitting}
            value={importNote}
            onChange={e => setImportNote(e.target.value)}
            maxLength={500}
          />
        </Space>
      </Modal>

      {/* 确认锁定弹窗 */}
      <Modal
        open={sealOpen}
        title={`确认锁定 ${month} 月度考勤`}
        okText="确认锁定汇总表"
        cancelText="取消"
        width={520}
        confirmLoading={sealSubmitting}
        okButtonProps={{ disabled: !hasFusionRows }}
        onOk={handleConfirmSeal}
        onCancel={() => {
          setSealOpen(false);
          setSealError(null);
        }}
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {sealError && <Alert type="error" showIcon title={sealError} />}
          {!hasFusionRows && (
            <Alert
              type="warning"
              showIcon
              title="尚未生成有效的月度考勤汇总表（汇总人数为 0）"
              description="请先点击右上角「生成考勤汇总」核对当月考勤数据，确认人数大于 0 后再执行锁定。"
            />
          )}
          <Alert
            type="warning"
            showIcon
            title="锁定前将自动核验以下全部条件"
            description="① 当月企业工作日历已配置完整；② 待处理错误（含考勤核查规则及培训补贴防重发拦截）全部清零；③ PM 逾期修正单全部审结；④ 跨 PM 同人同项目疑似重复出勤已核对；⑤ 已生成月度考勤汇总表且人数大于 0。锁定后汇总表将封存供人事导出及下游引用。"
          />
          <Input.TextArea
            rows={2}
            placeholder="选填：锁定说明"
            value={sealNote}
            onChange={e => setSealNote(e.target.value)}
            maxLength={500}
          />
        </Space>
      </Modal>
    </>
  );
}

export default AttendanceFusionPage;
