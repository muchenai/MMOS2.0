import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  DatePicker,
  Descriptions,
  Drawer,
  Form,
  Input,
  Modal,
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
import type { ColumnsType } from 'antd/es/table';
import dayjs, { type Dayjs } from 'dayjs';
import {
  BellOutlined,
  CheckCircleOutlined,
  DownloadOutlined,
  SettingOutlined,
  SyncOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { ScrollableListPage, ClampedCellText, DateRangePicker } from '@mmos/ui';
import {
  subsidiesApi,
  triggerSubsidyCsvDownload,
  type EligibilityRowOut,
  type ReferralBonusImportBatchOut,
  type ReferralBonusListOut,
  type ReferralBonusRecordOut,
  type RetentionListOut,
  type RetentionOpeningBatchOut,
  type RetentionPersonDetailOut,
  type RetentionTenureRowOut,
  type SpecialSubsidyListOut,
  type SpecialSubsidyRecordOut,
  type SubsidyAnomalyOut,
  type SubsidyEligibilityOut,
  type SubsidyOverviewOut,
  type SubsidyPoliciesOut,
  type SubsidyPolicyOut,
  type TrainingSubsidyListOut,
  type TrainingSubsidyRowOut,
} from './subsidiesApi';

const { Text, Title } = Typography;

type ActiveTab = 'special' | 'referrals' | 'eligibility' | 'retention' | 'training';

function parseMonthFromSearch(searchStr: string): string | null {
  const param = new URLSearchParams(searchStr).get('month');
  return param && /^\d{4}-\d{2}$/.test(param) ? param : null;
}

function parseTabFromSearch(searchStr: string): ActiveTab | null {
  const param = new URLSearchParams(searchStr).get('tab');
  if (
    param === 'special' ||
    param === 'referrals' ||
    param === 'eligibility' ||
    param === 'retention' ||
    param === 'training'
  ) {
    return param;
  }
  return null;
}

function initialMonthFromUrl(searchStr?: string): string {
  return parseMonthFromSearch(searchStr ?? window.location.search) ?? dayjs().format('YYYY-MM');
}

function initialTabFromUrl(searchStr?: string): ActiveTab {
  return parseTabFromSearch(searchStr ?? window.location.search) ?? 'special';
}

function errorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

const SPECIAL_STATUS_COLORS: Record<string, string> = {
  ACTIVE: 'green',
  PENDING_EFFECTIVE: 'blue',
  EXPIRED_STOPPED: 'default',
  RESIGNED_STOPPED: 'default',
  EXCLUDED_DISCONTINUED: 'orange',
  REVERTED_VOID: 'red',
  UNMATCHED_PERSON: 'volcano',
};

const RETENTION_STATUS_COLORS: Record<string, string> = {
  ACCUMULATING: 'processing',
  QUALIFIED_PENDING_NEXT_MONTH: 'gold',
  ACTIVE_IN_PROFILE: 'green',
  CANCELLED_CONVERSION: 'default',
  RESIGNED_RESET: 'red',
};

interface SubsidiesWorkbenchPageProps {
  search?: string;
}

export default function SubsidiesWorkbenchPage({ search }: SubsidiesWorkbenchPageProps = {}) {
  const [month, setMonth] = useState<string>(() => initialMonthFromUrl(search));
  const [activeTab, setActiveTab] = useState<ActiveTab>(() => initialTabFromUrl(search));

  const [overview, setOverview] = useState<SubsidyOverviewOut | null>(null);
  const [policiesData, setPoliciesData] = useState<SubsidyPoliciesOut | null>(null);
  const [specialData, setSpecialData] = useState<SpecialSubsidyListOut | null>(null);
  const [referralsData, setReferralsData] = useState<ReferralBonusListOut | null>(null);
  const [eligibilityData, setEligibilityData] = useState<SubsidyEligibilityOut | null>(null);
  const [retentionData, setRetentionData] = useState<RetentionListOut | null>(null);
  const [trainingData, setTrainingData] = useState<TrainingSubsidyListOut | null>(null);

  const [loading, setLoading] = useState<boolean>(false);
  const [pendingTabs, setPendingTabs] = useState<Partial<Record<ActiveTab, boolean>>>({});
  const tabLoading = pendingTabs[activeTab];
  const [pageError, setPageError] = useState<string>('');

  // Tab filters（输入框值与已提交关键词分离，避免每敲一个字并发打全部接口）
  const [specialStatus, setSpecialStatus] = useState<string>('');
  const [specialKind, setSpecialKind] = useState<string>('');
  const [specialSearchInput, setSpecialSearchInput] = useState<string>('');
  const [specialKeyword, setSpecialKeyword] = useState<string>('');
  const [referralSearchInput, setReferralSearchInput] = useState<string>('');
  const [referralKeyword, setReferralKeyword] = useState<string>('');
  const [retentionStatus, setRetentionStatus] = useState<string>('');
  const [retentionSearchInput, setRetentionSearchInput] = useState<string>('');
  const [retentionKeyword, setRetentionKeyword] = useState<string>('');
  const [trainingBasis, setTrainingBasis] = useState<string>('');
  const [trainingSearchInput, setTrainingSearchInput] = useState<string>('');
  const [trainingKeyword, setTrainingKeyword] = useState<string>('');

  // Action states
  const [busyAction, setBusyAction] = useState<string>('');

  // Modals & Drawers
  const [policyModalTarget, setPolicyModalTarget] = useState<SubsidyPolicyOut | null>(null);
  const [policyForm] = Form.useForm();

  const [specialSyncOpen, setSpecialSyncOpen] = useState<boolean>(false);
  const [specialSyncForm] = Form.useForm();

  const [referralImportOpen, setReferralImportOpen] = useState<boolean>(false);
  const [referralImportFile, setReferralImportFile] = useState<File | null>(null);
  const [referralImportNote, setReferralImportNote] = useState<string>('');
  const [lastReferralBatch, setLastReferralBatch] = useState<ReferralBonusImportBatchOut | null>(null);

  const [openingImportOpen, setOpeningImportOpen] = useState<boolean>(false);
  const [openingCutoffMonth, setOpeningCutoffMonth] = useState<string>(
    dayjs().subtract(1, 'month').format('YYYY-MM'),
  );
  const [openingImportFile, setOpeningImportFile] = useState<File | null>(null);
  const [openingImportNote, setOpeningImportNote] = useState<string>('');
  const [lastOpeningBatch, setLastOpeningBatch] = useState<RetentionOpeningBatchOut | null>(null);

  const [resolveAnomalyTarget, setResolveAnomalyTarget] = useState<SubsidyAnomalyOut | null>(null);
  const [resolveNote, setResolveNote] = useState<string>('');

  const [retentionDetailOpen, setRetentionDetailOpen] = useState<boolean>(false);
  const [retentionDetailLoading, setRetentionDetailLoading] = useState<boolean>(false);
  const [retentionDetailError, setRetentionDetailError] = useState<string>('');
  const [retentionDetail, setRetentionDetail] = useState<RetentionPersonDetailOut | null>(null);

  const canManage = overview?.can_manage === true;

  // 监听 URL ?month= / ?tab= 变化（支持从站内通知中心深链跳转切换）
  useEffect(() => {
    const applyFromSearch = (searchStr: string) => {
      const nextMonth = parseMonthFromSearch(searchStr);
      const nextTab = parseTabFromSearch(searchStr);
      if (nextMonth) setMonth(nextMonth);
      if (nextTab) setActiveTab(nextTab);
    };
    if (search !== undefined) {
      void Promise.resolve().then(() => applyFromSearch(search));
    }
    const onPopState = () => applyFromSearch(window.location.search);
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, [search]);

  const fetchSpecialTab = useCallback(
    (statusVal: string, kindVal: string, kwVal: string) =>
      subsidiesApi.specialList({
        month,
        ...(statusVal ? { status: statusVal } : {}),
        ...(kindVal ? { subsidy_kind: kindVal } : {}),
        ...(kwVal.trim() ? { keyword: kwVal.trim() } : {}),
      }),
    [month],
  );

  const fetchReferralsTab = useCallback(
    (kwVal: string) =>
      subsidiesApi.referralsList({
        month,
        ...(kwVal.trim() ? { keyword: kwVal.trim() } : {}),
      }),
    [month],
  );

  const fetchRetentionTab = useCallback(
    (statusVal: string, kwVal: string) =>
      subsidiesApi.retentionList({
        month,
        ...(statusVal ? { status: statusVal } : {}),
        ...(kwVal.trim() ? { keyword: kwVal.trim() } : {}),
      }),
    [month],
  );

  const fetchTrainingTab = useCallback(
    (basisVal: string, kwVal: string) =>
      subsidiesApi.trainingList({
        month,
        ...(basisVal ? { basis: basisVal } : {}),
        ...(kwVal.trim() ? { keyword: kwVal.trim() } : {}),
      }),
    [month],
  );

  const activeFiltersRef = useRef({
    specialStatus,
    specialKind,
    specialKeyword,
    referralKeyword,
    retentionStatus,
    retentionKeyword,
    trainingBasis,
    trainingKeyword,
  });
  useEffect(() => {
    activeFiltersRef.current = {
      specialStatus,
      specialKind,
      specialKeyword,
      referralKeyword,
      retentionStatus,
      retentionKeyword,
      trainingBasis,
      trainingKeyword,
    };
  }, [
    specialStatus,
    specialKind,
    specialKeyword,
    referralKeyword,
    retentionStatus,
    retentionKeyword,
    trainingBasis,
    trainingKeyword,
  ]);

  // 同一页签只接收最近一次查询，切月时整批废弃先前的请求。
  const requests = useRef({ month, all: 0, special: 0, referrals: 0, retention: 0, training: 0 });
  useLayoutEffect(() => {
    requests.current = { month, all: 0, special: 0, referrals: 0, retention: 0, training: 0 };
  }, [month]);

  async function refreshTab<T>(
    tab: Exclude<ActiveTab, 'eligibility'>,
    request: Promise<T>,
    apply: (data: T) => void,
    errorText: string,
  ) {
    const scope = requests.current;
    const version = ++scope[tab];
    const current = () => scope === requests.current && scope[tab] === version;
    setPendingTabs(prev => ({ ...prev, [tab]: true }));
    try {
      const data = await request;
      if (current()) apply(data);
    } catch (err) {
      if (current()) message.error(errorMessage(err, errorText));
    } finally {
      if (current()) setPendingTabs(prev => ({ ...prev, [tab]: false }));
    }
  }

  const refreshSpecialOnly = (status: string, kind: string, keyword: string) =>
    refreshTab('special', fetchSpecialTab(status, kind, keyword), setSpecialData, '刷新专项补贴列表失败');
  const refreshReferralsOnly = (keyword: string) =>
    refreshTab('referrals', fetchReferralsTab(keyword), setReferralsData, '刷新内推奖励列表失败');
  const refreshRetentionOnly = (status: string, keyword: string) =>
    refreshTab('retention', fetchRetentionTab(status, keyword), setRetentionData, '刷新稳岗累计列表失败');
  const refreshTrainingOnly = (basis: string, keyword: string) =>
    refreshTab('training', fetchTrainingTab(basis, keyword), setTrainingData, '刷新培训补贴明细失败');

  const loadAll = useCallback(async () => {
    const scope = requests.current;
    if (scope.month !== month) return;
    const version = ++scope.all;
    const current = () => scope === requests.current && scope.all === version;
    const f = activeFiltersRef.current;
    const special = ++scope.special;
    const referrals = ++scope.referrals;
    const retention = ++scope.retention;
    const training = ++scope.training;
    setLoading(true);
    setPendingTabs({});
    setPageError('');
    try {
      const [ov, pol, sp, rf, el, rt, tr] = await Promise.all([
        subsidiesApi.overview(month),
        subsidiesApi.policies(),
        fetchSpecialTab(f.specialStatus, f.specialKind, f.specialKeyword),
        fetchReferralsTab(f.referralKeyword),
        subsidiesApi.eligibility(month),
        fetchRetentionTab(f.retentionStatus, f.retentionKeyword),
        fetchTrainingTab(f.trainingBasis, f.trainingKeyword),
      ]);
      if (!current()) return;
      setOverview(ov);
      setPoliciesData(pol);
      setEligibilityData(el);
      if (special === scope.special) setSpecialData(sp);
      if (referrals === scope.referrals) setReferralsData(rf);
      if (retention === scope.retention) setRetentionData(rt);
      if (training === scope.training) setTrainingData(tr);
    } catch (err) {
      if (current()) setPageError(errorMessage(err, '加载补贴与稳岗数据失败，请稍后重试'));
    } finally {
      if (current()) setLoading(false);
    }
  }, [month, fetchSpecialTab, fetchReferralsTab, fetchRetentionTab, fetchTrainingTab]);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (!active) return;
      setSpecialData(null);
      setReferralsData(null);
      setRetentionData(null);
      setTrainingData(null);
      setEligibilityData(null);
      setOverview(null);
      void loadAll();
    });
    return () => { active = false; };
  }, [loadAll]);

  const policyMap = useMemo(() => {
    const map: Record<string, SubsidyPolicyOut> = {};
    for (const item of policiesData?.items ?? []) {
      map[item.policy_key] = item;
    }
    return map;
  }, [policiesData]);

  // -------------------------------------------------------------------------
  // Actions
  // -------------------------------------------------------------------------

  const openPolicyModal = (policyKey: string) => {
    const target = policyMap[policyKey];
    if (!target) return;
    setPolicyModalTarget(target);
    policyForm.setFieldsValue({
      monthly_amount: target.monthly_amount,
      threshold_days: target.threshold_days ?? '50',
      valid_until_month: target.valid_until_month ? dayjs(target.valid_until_month, 'YYYY-MM') : null,
      effective_from_month: target.effective_from_month
        ? dayjs(target.effective_from_month, 'YYYY-MM')
        : null,
      reason: '',
    });
  };

  const handleSavePolicy = async () => {
    if (!policyModalTarget) return;
    try {
      const vals = await policyForm.validateFields();
      setBusyAction('policy');
      const isRetention = policyModalTarget.policy_key === 'RETENTION_SUBSIDY';
      const payload: {
        policy_key: 'INTERNSHIP_SUBSIDY' | 'COMMUTE_SUBSIDY' | 'RETENTION_SUBSIDY';
        monthly_amount: string;
        threshold_days?: string | null;
        valid_until_month?: string | null;
        effective_from_month?: string | null;
        reason: string;
        expected_version: number;
      } = {
        policy_key: policyModalTarget.policy_key as
          | 'INTERNSHIP_SUBSIDY'
          | 'COMMUTE_SUBSIDY'
          | 'RETENTION_SUBSIDY',
        monthly_amount: String(vals.monthly_amount).trim(),
        reason: String(vals.reason).trim(),
        expected_version: policyModalTarget.version,
      };
      if (isRetention) {
        if (vals.threshold_days) {
          payload.threshold_days = String(vals.threshold_days).trim();
        }
        payload.effective_from_month = vals.effective_from_month
          ? (vals.effective_from_month as Dayjs).format('YYYY-MM')
          : null;
      } else {
        payload.valid_until_month = vals.valid_until_month
          ? (vals.valid_until_month as Dayjs).format('YYYY-MM')
          : null;
      }
      await subsidiesApi.updatePolicy(payload);
      message.success(`已更新「${policyModalTarget.policy_label}」标准配置并记录变更留痕`);
      setPolicyModalTarget(null);
      await loadAll();
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      message.error(errorMessage(err, '保存补贴标准配置失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleSyncSpecial = async () => {
    try {
      const vals = await specialSyncForm.validateFields();
      const range = vals.dateRange as [Dayjs, Dayjs] | undefined;
      setBusyAction('special-sync');
      const res = await subsidiesApi.syncSpecial(
        range
          ? {
              start_date: range[0].format('YYYY-MM-DD'),
              end_date: range[1].format('YYYY-MM-DD'),
              month,
            }
          : { month },
      );
      message.success(
        `飞书专项补贴同步完成：拉取 ${res.fetched_instances} 张审批单、入账 ${res.synced_rows} 条明细` +
          (res.excluded_discontinued_rows > 0
            ? `（已排除停发类型 ${res.excluded_discontinued_rows} 条）`
            : '') +
          (res.unmatched_rows > 0 ? `（待核对人员 ${res.unmatched_rows} 条）` : ''),
      );
      setSpecialSyncOpen(false);
      await loadAll();
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      message.error(errorMessage(err, '同步飞书专项补贴审批失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleToggleSpecialMonthlyCheck = async (
    record: SpecialSubsidyRecordOut,
    checked: boolean,
  ) => {
    setBusyAction(`check-${record.id}`);
    try {
      await subsidiesApi.confirmSpecialMonthlyCheck(record.id, {
        month,
        eligible_to_receive: checked,
        note: checked ? '确认本月领取' : '本月暂不领取',
      });
      message.success(`已更新 ${record.person_name || record.serial_number} 的 ${month} 领取确认状态`);
      await loadAll();
    } catch (err) {
      message.error(errorMessage(err, '更新本月领取确认状态失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleSyncReferralsMaster = async () => {
    setBusyAction('referral-sync');
    try {
      const res = await subsidiesApi.syncReferralsMaster(month);
      message.success(
        `人员主库内推奖励同步完成：扫描 ${res.scanned_snapshots} 条快照，新增 ${res.created_count} 条，幂等跳过 ${res.skipped_duplicate_count} 条`,
      );
      await loadAll();
    } catch (err) {
      message.error(errorMessage(err, '同步人员主库内推奖励失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleImportReferrals = async () => {
    if (!referralImportFile) {
      message.warning('请先选择需要导入的 .xlsx 或 .csv 文件');
      return;
    }
    setBusyAction('referral-import');
    try {
      const res = await subsidiesApi.importReferrals(month, referralImportFile, referralImportNote);
      setLastReferralBatch(res);
      if (res.error_count > 0) {
        message.warning(
          `整批已拦截未入库（发现 ${res.error_count} 条校验异常），请查看逐行错误修正后重传`,
        );
      } else {
        message.success(
          `内推奖励导入成功：新增 ${res.imported_count} 条，幂等跳过重复 ${res.skipped_duplicate_count} 条`,
        );
        setReferralImportOpen(false);
        setReferralImportFile(null);
        setReferralImportNote('');
      }
      await loadAll();
    } catch (err) {
      message.error(errorMessage(err, '导入招聘内推奖励底表失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleScanAnomalies = async () => {
    setBusyAction('scan-anomalies');
    try {
      const res = await subsidiesApi.scanAnomalies(month);
      if (requests.current.month !== month) return;
      setEligibilityData(res);
      message.success(
        `已完成 ${month} 岗位与工作地点矛盾巡检（当前未核正 ${res.open_anomaly_count} 条，已核正记录自动消警）`,
      );
      await loadAll();
    } catch (err) {
      message.error(errorMessage(err, '巡检补贴资格矛盾异常失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handlePushAnomalies = async () => {
    setBusyAction('push-anomalies');
    try {
      const res = await subsidiesApi.pushAnomalies(month);
      if (res.status === 'SENT') {
        message.success(`已向 ${res.recipient_count} 位负责人推送 ${res.anomaly_count} 条矛盾异常通知`);
      } else {
        message.warning(res.failure_reason || '未找到目标角色人员，已记录推送日志');
      }
      await loadAll();
    } catch (err) {
      message.error(errorMessage(err, '推送矛盾异常通知失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleResolveAnomaly = async () => {
    if (!resolveAnomalyTarget) return;
    if (!resolveNote.trim()) {
      message.warning('请填写核正处理说明');
      return;
    }
    setBusyAction('resolve-anomaly');
    try {
      await subsidiesApi.resolveAnomaly(resolveAnomalyTarget.id, resolveNote.trim());
      message.success('已标记该补贴资格矛盾异常为已核正');
      setResolveAnomalyTarget(null);
      setResolveNote('');
      await loadAll();
    } catch (err) {
      message.error(errorMessage(err, '标记异常核正失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleImportRetentionOpening = async () => {
    if (!openingImportFile) {
      message.warning('请先选择期初历史累计出勤 .xlsx 或 .csv 文件');
      return;
    }
    setBusyAction('opening-import');
    try {
      const res = await subsidiesApi.importRetentionOpening(
        openingCutoffMonth,
        openingImportFile,
        openingImportNote,
      );
      setLastOpeningBatch(res);
      if (res.error_count > 0) {
        message.warning(
          `期初导入已整批拦截（发现 ${res.error_count} 条校验异常），请修正后重新上传`,
        );
      } else {
        message.success(`稳岗期初累计导入成功：共更新 ${res.imported_count} 名日薪实习生`);
        setOpeningImportOpen(false);
        setOpeningImportFile(null);
        setOpeningImportNote('');
      }
      await loadAll();
    } catch (err) {
      message.error(errorMessage(err, '导入稳岗期初累计出勤失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleSyncRetentionMonth = async () => {
    setBusyAction('retention-sync');
    try {
      const res = await subsidiesApi.syncRetentionMonth(month);
      message.success(
        `${month} 稳岗累计核算完成：处理 ${res.processed_count} 人，新达标 ${res.newly_qualified_count} 人，次月入档 ${res.synced_to_profile_count} 人` +
          (res.cancelled_conversion_count > 0 ? `，转全职当月取消 ${res.cancelled_conversion_count} 人` : '') +
          (res.resigned_reset_count > 0 ? `，离职清零 ${res.resigned_reset_count} 人` : ''),
      );
      await loadAll();
    } catch (err) {
      message.error(errorMessage(err, '按月累加稳岗出勤失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleOpenRetentionDetail = async (personId: number) => {
    setRetentionDetailOpen(true);
    setRetentionDetailLoading(true);
    setRetentionDetailError('');
    setRetentionDetail(null);
    try {
      const detail = await subsidiesApi.retentionDetail(personId);
      setRetentionDetail(detail);
    } catch (err) {
      setRetentionDetailError(errorMessage(err, '加载员工稳岗累计明细失败'));
    } finally {
      setRetentionDetailLoading(false);
    }
  };

  const handleExportSpecial = async () => {
    setBusyAction('special-export');
    try {
      const res = await subsidiesApi.exportSpecial(month);
      triggerSubsidyCsvDownload(res.filename, res.content_csv);
      message.success(`已导出 ${month} 专项补贴台账（AK，共 ${res.row_count} 条），并记录审计指纹`);
    } catch (err) {
      message.error(errorMessage(err, '导出专项补贴台账失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleExportReferrals = async () => {
    setBusyAction('referrals-export');
    try {
      const res = await subsidiesApi.exportReferrals(month);
      triggerSubsidyCsvDownload(res.filename, res.content_csv);
      message.success(`已导出 ${month} 内推奖励独立子台账（共 ${res.row_count} 条），并记录审计指纹`);
    } catch (err) {
      message.error(errorMessage(err, '导出内推奖励底表失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleExportInternship = async () => {
    setBusyAction('internship-export');
    try {
      const res = await subsidiesApi.exportInternship(month);
      triggerSubsidyCsvDownload(res.filename, res.content_csv);
      message.success(`已导出 ${month} 见习补贴名单（AP，共 ${res.row_count} 人），并记录审计指纹`);
    } catch (err) {
      message.error(errorMessage(err, '导出见习补贴名单失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleExportCommute = async () => {
    setBusyAction('commute-export');
    try {
      const res = await subsidiesApi.exportCommute(month);
      triggerSubsidyCsvDownload(res.filename, res.content_csv);
      message.success(
        `已导出 ${month} 线下小语种通勤补贴名单（AL，共 ${res.row_count} 人），并记录审计指纹`,
      );
    } catch (err) {
      message.error(errorMessage(err, '导出线下小语种通勤补贴名单失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleExportRetention = async () => {
    setBusyAction('retention-export');
    try {
      const res = await subsidiesApi.exportRetentionQualified(month);
      triggerSubsidyCsvDownload(res.filename, res.content_csv);
      message.success(`已导出 ${month} 稳岗达标资格清单（共 ${res.row_count} 人），并记录审计指纹`);
    } catch (err) {
      message.error(errorMessage(err, '导出稳岗达标资格清单失败'));
    } finally {
      setBusyAction('');
    }
  };

  const handleExportTraining = async () => {
    setBusyAction('training-export');
    try {
      const res = await subsidiesApi.exportTrainingReadonly(month);
      triggerSubsidyCsvDownload(res.filename, res.content_csv);
      message.success(`已导出 ${month} 培训补贴明细（共 ${res.row_count} 条），未修改原表状态`);
    } catch (err) {
      message.error(errorMessage(err, '导出培训补贴核对表失败'));
    } finally {
      setBusyAction('');
    }
  };

  // -------------------------------------------------------------------------
  // Columns
  // -------------------------------------------------------------------------

  const specialColumns: ColumnsType<SpecialSubsidyRecordOut> = [
    {
      title: '审批单号',
      dataIndex: 'serial_number',
      width: 136,
      ellipsis: true,
      render: (val, rec) => val || rec.instance_code,
    },
    {
      title: '受益员工',
      key: 'person',
      width: 154,
      render: (_, rec) => (
        <Space orientation="vertical" size={0}>
          <Text strong>{rec.person_name || '未匹配人员'}</Text>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {rec.employee_no || rec.beneficiary_open_id || '—'} · {rec.employment_status_label}
          </Text>
        </Space>
      ),
    },
    { title: '申请类型', dataIndex: 'application_type', width: 140, ellipsis: true, render: (v) => v || '—' },
    {
      title: '补贴类型',
      dataIndex: 'subsidy_kind_label',
      width: 108,
      render: (v, rec) => <Tag color={rec.subsidy_kind === 'RECURRING' ? 'blue' : 'default'}>{v}</Tag>,
    },
    {
      title: '补贴金额（元）',
      dataIndex: 'amount',
      width: 112,
      align: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v) => <Text strong>¥{v}</Text>,
    },
    {
      title: '发放周期',
      key: 'period',
      width: 138,
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (_, rec) =>
        rec.subsidy_kind === 'RECURRING'
          ? `${rec.first_payout_month || '—'} 至 ${rec.last_payout_month || '长期'}`
          : rec.first_payout_month || '—',
    },
    {
      title: '台账状态',
      dataIndex: 'status_label',
      width: 116,
      render: (label, rec) => (
        <Tag color={SPECIAL_STATUS_COLORS[rec.status] ?? 'default'}>{label}</Tag>
      ),
    },
    {
      title: `${month} 领取确认`,
      key: 'monthCheck',
      width: 138,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (_, rec) => {
        if (rec.subsidy_kind !== 'RECURRING' || rec.status !== 'ACTIVE') {
          return <Text type="secondary">—</Text>;
        }
        return (
          <Switch
            size="small"
            checked={rec.month_eligible_to_receive !== false}
            disabled={!canManage}
            loading={busyAction === `check-${rec.id}`}
            checkedChildren="本月领取"
            unCheckedChildren="本月停领"
            onChange={(checked) => void handleToggleSpecialMonthlyCheck(rec, checked)}
          />
        );
      },
    },
    {
      title: '申请理由与状态说明',
      key: 'reason',
      width: 240,
      render: (_, rec) => (
        <ClampedCellText text={[rec.reason, rec.remark, rec.status_note].filter(Boolean).join('｜')} />
      ),
    },
  ];

  const referralColumns: ColumnsType<ReferralBonusRecordOut> = [
    { title: '归属月', dataIndex: 'payout_month', width: 100 },
    { title: '员工编号', dataIndex: 'employee_no', width: 130 },
    { title: '姓名', dataIndex: 'person_name', width: 110 },
    { title: '在职状态', dataIndex: 'employment_status_label', width: 100 },
    {
      title: '内推奖励（元）',
      dataIndex: 'amount',
      width: 130,
      align: 'right',
      render: (v) => <Text strong>¥{v}</Text>,
    },
    {
      title: '数据来源',
      dataIndex: 'source_kind_label',
      width: 130,
      render: (v) => <Tag>{v}</Tag>,
    },
    { title: '来源标识/被推荐人', dataIndex: 'source_key', width: 180, render: (v) => v || '—' },
    {
      title: '备注',
      dataIndex: 'note',
      width: 220,
      render: (v) => <ClampedCellText text={v || '—'} />,
    },
  ];

  const eligibilityColumns: ColumnsType<EligibilityRowOut> = [
    { title: '员工编号', dataIndex: 'employee_no', width: 130 },
    { title: '姓名', dataIndex: 'person_name', width: 110 },
    { title: '部门', dataIndex: 'department_name', width: 140, render: (v) => v || '—' },
    { title: '岗位名称', dataIndex: 'position_name', width: 170, render: (v) => v || '—' },
    { title: '工作地点', dataIndex: 'work_location_name', width: 140, render: (v) => v || '—' },
    { title: '在职状态', dataIndex: 'employment_status_label', width: 100 },
    {
      title: '月标准额（元）',
      dataIndex: 'monthly_standard',
      width: 120,
      align: 'right',
      render: (v) => <Text strong>¥{v}</Text>,
    },
    {
      title: '当月资格状态',
      dataIndex: 'status_label',
      width: 150,
      render: (v, rec) => <Tag color={rec.eligible ? 'green' : 'default'}>{v}</Tag>,
    },
    {
      title: '判定依据与说明',
      key: 'basis',
      width: 260,
      render: (_, rec) => <ClampedCellText text={[rec.source_basis, rec.note].filter(Boolean).join('｜')} />,
    },
  ];

  const anomalyColumns: ColumnsType<SubsidyAnomalyOut> = [
    { title: '异常类别', dataIndex: 'anomaly_kind_label', width: 180 },
    { title: '员工编号', dataIndex: 'employee_no', width: 130 },
    { title: '姓名', dataIndex: 'person_name', width: 110 },
    { title: '主库岗位', dataIndex: 'position_name', width: 160 },
    { title: '主库工作地点', dataIndex: 'work_location_name', width: 130 },
    {
      title: '异常说明',
      dataIndex: 'summary',
      width: 280,
      render: (v) => <ClampedCellText text={v} />,
    },
    {
      title: '状态',
      key: 'resolved',
      width: 100,
      render: (_, rec) =>
        rec.is_resolved ? <Tag color="green">已核正</Tag> : <Tag color="red">待核正</Tag>,
    },
    {
      title: '操作',
      key: 'action',
      width: 120,
      fixed: 'right',
      render: (_, rec) =>
        rec.is_resolved ? (
          <Text type="secondary">{rec.resolved_note || '已处理'}</Text>
        ) : rec.id <= 0 ? (
          <Text type="secondary">待巡检落库</Text>
        ) : (
          <Button
            type="link"
            size="small"
            disabled={!canManage}
            onClick={() => {
              setResolveAnomalyTarget(rec);
              setResolveNote('');
            }}
          >
            标记已核正
          </Button>
        ),
    },
  ];

  const retentionColumns: ColumnsType<RetentionTenureRowOut> = [
    {
      title: '员工编号',
      dataIndex: 'employee_no',
      width: 156,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
    },
    {
      title: '姓名',
      dataIndex: 'person_name',
      width: 104,
      ellipsis: true,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v, rec) => (
        <Button type="link" style={{ padding: 0 }} onClick={() => void handleOpenRetentionDetail(rec.person_id)}>
          {v}
        </Button>
      ),
    },
    {
      title: '岗位',
      dataIndex: 'position_name',
      width: 168,
      ellipsis: true,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v) => v || '—',
    },
    {
      title: '工作地点',
      dataIndex: 'work_location_name',
      width: 136,
      ellipsis: true,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v) => v || '—',
    },
    {
      title: '在职状态',
      dataIndex: 'employment_status_label',
      width: 96,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
    },
    {
      title: '任职段',
      dataIndex: 'tenure_seq',
      width: 88,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v) => `第${v}段`,
    },
    {
      title: '期初天数',
      dataIndex: 'opening_days',
      width: 96,
      align: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
    },
    {
      title: '当前累计总出勤（含加班）',
      dataIndex: 'cumulative_days',
      width: 204,
      align: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v, rec) => (
        <Text strong>
          {v} / {rec.threshold_days} 天
        </Text>
      ),
    },
    {
      title: '达标月',
      dataIndex: 'qualified_month',
      width: 104,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v) => v || '—',
    },
    {
      title: '入档生效月',
      dataIndex: 'effective_month',
      width: 112,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v) => v || '—',
    },
    {
      title: `${month} 资格状态`,
      dataIndex: 'month_status_label',
      width: 184,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v, rec) => (
        <Tag color={RETENTION_STATUS_COLORS[rec.status] ?? 'default'} style={{ marginInlineEnd: 0, whiteSpace: 'nowrap' }}>
          {v}
        </Tag>
      ),
    },
    {
      title: '薪资档案联动',
      key: 'profileSync',
      width: 156,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (_, rec) =>
        rec.profile_retention_active === true ? (
          <Tag color="green" style={{ marginInlineEnd: 0, whiteSpace: 'nowrap' }}>
            已入档（{rec.profile_retention_effective_month || '生效'}）
          </Tag>
        ) : rec.profile_retention_active === false ? (
          <Tag style={{ marginInlineEnd: 0, whiteSpace: 'nowrap' }}>未生效/已取消</Tag>
        ) : (
          <Text type="secondary" style={{ whiteSpace: 'nowrap' }}>尚未建薪资档案</Text>
        ),
    },
    {
      title: '明细',
      key: 'detail',
      width: 120,
      fixed: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (_, rec) => (
        <Button type="link" size="small" style={{ whiteSpace: 'nowrap' }} onClick={() => void handleOpenRetentionDetail(rec.person_id)}>
          查看月度明细
        </Button>
      ),
    },
  ];

  const trainingColumns: ColumnsType<TrainingSubsidyRowOut> = [
    { title: '候选人姓名', dataIndex: 'candidate_name', width: 140 },
    { title: '员工编号', dataIndex: 'employee_no', width: 150, render: (v) => v || '—' },
    { title: '培训项目', dataIndex: 'project_name', width: 160, render: (v) => v || '—' },
    { title: '培训部门', dataIndex: 'department_name', width: 140, render: (v) => v || '—' },
    { title: '补贴依据', dataIndex: 'basis_label', width: 200 },
    { title: '天数', dataIndex: 'days', width: 85, align: 'right' },
    {
      title: '应发金额（元）',
      dataIndex: 'amount',
      width: 120,
      align: 'right',
      render: (v) => <Text strong>¥{v}</Text>,
    },
    {
      title: '锁账状态',
      dataIndex: 'downstream_locked_at',
      width: 140,
      render: (v) => (v ? <Tag color="blue">已锁账</Tag> : <Tag>未锁账</Tag>),
    },
    {
      title: '更新时间',
      dataIndex: 'updated_at',
      width: 170,
      render: (v) => (v ? dayjs(v).format('YYYY-MM-DD HH:mm') : '—'),
    },
  ];

  // -------------------------------------------------------------------------
  // Render
  // -------------------------------------------------------------------------

  const headerControls = (
    <Space wrap>
      <DatePicker
        picker="month"
        allowClear={false}
        value={dayjs(month, 'YYYY-MM')}
        onChange={(d) => {
          if (d) setMonth(d.format('YYYY-MM'));
        }}
      />
      <Button icon={<SyncOutlined />} loading={loading} onClick={() => void loadAll()}>
        刷新台账
      </Button>
    </Space>
  );

  return (
    <>
      <ScrollableListPage
        title="补贴与稳岗"
        activeKey={activeTab}
        onTabChange={(k) => setActiveTab(k as ActiveTab)}
        tabs={[
          { key: 'special', label: `专项补贴 (${specialData?.total_count ?? 0})` },
          { key: 'referrals', label: `内推奖励 (${referralsData?.total_count ?? 0})` },
          {
            key: 'eligibility',
            label: `见习与小语种通勤资格${(eligibilityData?.open_anomaly_count ?? 0) > 0 ? `（异常 ${eligibilityData?.open_anomaly_count}）` : ''}`,
          },
          { key: 'retention', label: `稳岗满 50 天达标 (${retentionData?.items?.length ?? 0})` },
          { key: 'training', label: `培训补贴明细 (${trainingData?.total_count ?? 0})` },
        ]}
        actions={headerControls}
        filters={
          <Row gutter={[12, 12]} align="stretch">
            <Col xs={12} sm={8} md={8} lg={8} xl={8} xxl={4} style={{ display: 'flex', minWidth: 0 }}>
              <Card size="small" style={{ width: '100%', height: '100%', minWidth: 0 }}>
                <Statistic
                  title="专项补贴有效"
                  value={overview?.special_active_count ?? 0}
                  suffix={`条 / ¥${overview?.special_active_amount ?? '0.00'}`}
                  styles={{ content: { fontSize: 15, overflowWrap: 'anywhere' } }}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} md={8} lg={8} xl={8} xxl={4} style={{ display: 'flex', minWidth: 0 }}>
              <Card size="small" style={{ width: '100%', height: '100%', minWidth: 0 }}>
                <Statistic
                  title="内推奖励（独立）"
                  value={overview?.referral_count ?? 0}
                  suffix={`条 / ¥${overview?.referral_amount ?? '0.00'}`}
                  styles={{ content: { fontSize: 15, overflowWrap: 'anywhere' } }}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} md={8} lg={8} xl={8} xxl={4} style={{ display: 'flex', minWidth: 0 }}>
              <Card size="small" style={{ width: '100%', height: '100%', minWidth: 0 }}>
                <Statistic
                  title="见习补贴有效"
                  value={overview?.internship_active_count ?? 0}
                  suffix={`人 · 标准 ¥${String(overview?.internship_monthly_standard ?? '200').replace(/\.00$/, '')}/月`}
                  styles={{ content: { fontSize: 15, overflowWrap: 'anywhere' } }}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} md={8} lg={8} xl={8} xxl={4} style={{ display: 'flex', minWidth: 0 }}>
              <Card size="small" style={{ width: '100%', height: '100%', minWidth: 0 }}>
                <Statistic
                  title="小语种通勤资格"
                  value={overview?.commute_eligible_count ?? 0}
                  suffix={`人 · 异常 ${overview?.open_anomaly_count ?? 0}`}
                  styles={{ content: { fontSize: 15, overflowWrap: 'anywhere' } }}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} md={8} lg={8} xl={8} xxl={4} style={{ display: 'flex', minWidth: 0 }}>
              <Card size="small" style={{ width: '100%', height: '100%', minWidth: 0 }}>
                <Statistic
                  title="稳岗当月生效"
                  value={overview?.retention_active_for_month_count ?? 0}
                  suffix={`人 · 待入档 ${overview?.retention_qualified_pending_count ?? 0}`}
                  styles={{ content: { fontSize: 15, overflowWrap: 'anywhere' } }}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} md={8} lg={8} xl={8} xxl={4} style={{ display: 'flex', minWidth: 0 }}>
              <Card size="small" style={{ width: '100%', height: '100%', minWidth: 0 }}>
                <Statistic
                  title="培训补贴"
                  value={overview?.training_payable_count ?? 0}
                  suffix={`条 / ¥${overview?.training_payable_amount ?? '0.00'}`}
                  styles={{ content: { fontSize: 15, overflowWrap: 'anywhere' } }}
                />
              </Card>
            </Col>
          </Row>
        }
      >
        <div
          style={{
            gridRow: '1 / -1',
            minWidth: 0,
            minHeight: 0,
            width: '100%',
            overflowY: 'auto',
            overflowX: 'hidden',
            padding: 12,
            boxSizing: 'border-box',
          }}
        >
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
              width: '100%',
              minWidth: 0,
            }}
          >
            {pageError ? (
              <Alert
                type="error"
                showIcon
                title="数据加载失败"
                description={pageError}
              />
            ) : null}

            {activeTab === 'special' ? (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                  width: '100%',
                  minWidth: 0,
                }}
              >
                <Alert
                  type="info"
                  showIcon
                  title="专项补贴唯一来源为飞书「专项补贴/奖金申请通道」审批单据，与项目专项激励方案、内推奖励严格隔离；已停发类型（如 PMO 方案入库奖）同步时自动排除留痕。"
                />
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 12,
                    width: '100%',
                    minWidth: 0,
                  }}
                >
                  <Space wrap>
                    <Select
                      allowClear
                      placeholder="按状态筛选"
                      style={{ width: 160 }}
                      value={specialStatus || undefined}
                      onChange={(v) => {
                        const next = v ?? '';
                        setSpecialStatus(next);
                        void refreshSpecialOnly(next, specialKind, specialKeyword);
                      }}
                      options={[
                        { value: 'ACTIVE', label: '发放中' },
                        { value: 'PENDING_EFFECTIVE', label: '待生效' },
                        { value: 'EXPIRED_STOPPED', label: '已到期止付' },
                        { value: 'RESIGNED_STOPPED', label: '离职自动止付' },
                        { value: 'EXCLUDED_DISCONTINUED', label: '已停发类型排除' },
                        { value: 'REVERTED_VOID', label: '审批已撤销失效' },
                        { value: 'UNMATCHED_PERSON', label: '人员未匹配' },
                      ]}
                    />
                    <Select
                      allowClear
                      placeholder="补贴类型"
                      style={{ width: 150 }}
                      value={specialKind || undefined}
                      onChange={(v) => {
                        const next = v ?? '';
                        setSpecialKind(next);
                        void refreshSpecialOnly(specialStatus, next, specialKeyword);
                      }}
                      options={[
                        { value: 'ONE_TIME', label: '一次性奖金/补贴' },
                        { value: 'RECURRING', label: '周期性（每月）' },
                      ]}
                    />
                    <Input.Search
                      allowClear
                      placeholder="搜单号 / 姓名 / 工号 / 申请类型"
                      style={{ width: 300, maxWidth: '100%' }}
                      value={specialSearchInput}
                      onChange={(e) => {
                        const val = e.target.value;
                        setSpecialSearchInput(val);
                        if (!val && specialKeyword) {
                          setSpecialKeyword('');
                          void refreshSpecialOnly(specialStatus, specialKind, '');
                        }
                      }}
                      onSearch={(val) => {
                        setSpecialKeyword(val);
                        void refreshSpecialOnly(specialStatus, specialKind, val);
                      }}
                    />
                  </Space>
                  <Space wrap>
                    {canManage ? (
                      <Button
                        type="primary"
                        icon={<SyncOutlined />}
                        onClick={() => {
                          specialSyncForm.resetFields();
                          setSpecialSyncOpen(true);
                        }}
                      >
                        同步飞书专项补贴审批
                      </Button>
                    ) : null}
                    {(() => {
                      const specialEmpty = (specialData?.items?.length ?? 0) === 0;
                      const exportBtn = (
                        <Button
                          icon={<DownloadOutlined />}
                          loading={busyAction === 'special-export'}
                          disabled={specialEmpty}
                          onClick={() => void handleExportSpecial()}
                        >
                          导出专项补贴底表
                        </Button>
                      );
                      return specialEmpty ? (
                        <Tooltip title="当前暂无可导出的专项补贴记录">
                          <span style={{ display: 'inline-block' }}>{exportBtn}</span>
                        </Tooltip>
                      ) : (
                        exportBtn
                      );
                    })()}
                  </Space>
                </div>
                <Table
                  rowKey="id"
                  size="small"
                  loading={loading || tabLoading}
                  columns={specialColumns}
                  dataSource={specialData?.items ?? []}
                  scroll={{ x: 1280 }}
                  pagination={{ pageSize: 20, showTotal: (t) => `共 ${t} 条` }}
                />
              </div>
            ) : null}

            {activeTab === 'referrals' ? (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                  width: '100%',
                  minWidth: 0,
                }}
              >
                <Alert
                  type="info"
                  showIcon
                  title="内推奖励独立成台账，绝不与专项补贴混同；支持同步人员主库内推字段及过渡期批量导入招聘内推名单（按工号/身份证文本防截断，有异常行整批拦截不入库）。"
                />
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 12,
                    width: '100%',
                    minWidth: 0,
                  }}
                >
                  <Input.Search
                    allowClear
                    placeholder="搜姓名 / 工号 / 来源标识"
                    style={{ width: 240 }}
                    value={referralSearchInput}
                    onChange={(e) => {
                      const val = e.target.value;
                      setReferralSearchInput(val);
                      if (!val && referralKeyword) {
                        setReferralKeyword('');
                        void refreshReferralsOnly('');
                      }
                    }}
                    onSearch={(val) => {
                      setReferralKeyword(val);
                      void refreshReferralsOnly(val);
                    }}
                  />
                  <Space wrap>
                    {canManage ? (
                      <>
                        <Button
                          icon={<SyncOutlined />}
                          loading={busyAction === 'referral-sync'}
                          onClick={() => void handleSyncReferralsMaster()}
                        >
                          同步人员主库内推字段
                        </Button>
                        <Button
                          type="primary"
                          icon={<UploadOutlined />}
                          onClick={() => {
                            setLastReferralBatch(null);
                            setReferralImportOpen(true);
                          }}
                        >
                          导入招聘内推底表
                        </Button>
                      </>
                    ) : null}
                    <Button
                      icon={<DownloadOutlined />}
                      loading={busyAction === 'referrals-export'}
                      onClick={() => void handleExportReferrals()}
                    >
                      导出内推奖励底表
                    </Button>
                  </Space>
                </div>
                <Table
                  rowKey="id"
                  size="small"
                  loading={loading || tabLoading}
                  columns={referralColumns}
                  dataSource={referralsData?.items ?? []}
                  scroll={{ x: 'max-content' }}
                  pagination={{ pageSize: 20, showTotal: (t) => `共 ${t} 条` }}
                />
                {(referralsData?.batches?.length ?? 0) > 0 ? (
                  <Card size="small" title="最近导入批次记录">
                    <Table
                      rowKey="id"
                      size="small"
                      pagination={false}
                      scroll={{ x: 'max-content' }}
                      dataSource={referralsData?.batches ?? []}
                      columns={[
                        { title: '归属月', dataIndex: 'month', width: 95 },
                        { title: '文件名', dataIndex: 'filename', width: 220 },
                        {
                          title: '状态',
                          dataIndex: 'status_label',
                          width: 170,
                          render: (v, b) => (
                            <Tag color={b.error_count > 0 ? 'red' : 'green'}>{v}</Tag>
                          ),
                        },
                        {
                          title: '总行/新增/重复/异常',
                          key: 'cnt',
                          width: 170,
                          render: (_, b) =>
                            `${b.row_count} / ${b.imported_count} / ${b.skipped_duplicate_count} / ${b.error_count}`,
                        },
                        { title: '操作人', dataIndex: 'actor_name', width: 110, render: (v) => v || '—' },
                        {
                          title: '时间',
                          dataIndex: 'created_at',
                          width: 160,
                          render: (v) => dayjs(v).format('YYYY-MM-DD HH:mm'),
                        },
                      ]}
                    />
                  </Card>
                ) : null}
              </div>
            ) : null}

            {activeTab === 'eligibility' ? (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 16,
                  width: '100%',
                  minWidth: 0,
                }}
              >
                <Card
                  size="small"
                  title={`见习补贴名单 · 当前标准 ¥${eligibilityData?.internship_policy.monthly_amount ?? '200.00'}/月 · 有效期至 ${eligibilityData?.internship_policy.valid_until_month ?? '长期'}`}
                  extra={
                    <Space wrap>
                      {canManage ? (
                        <Button
                          size="small"
                          icon={<SettingOutlined />}
                          onClick={() => openPolicyModal('INTERNSHIP_SUBSIDY')}
                        >
                          维护见习标准/截止月
                        </Button>
                      ) : null}
                      <Button
                        size="small"
                        icon={<DownloadOutlined />}
                        loading={busyAction === 'internship-export'}
                        onClick={() => void handleExportInternship()}
                      >
                        导出见习名单
                      </Button>
                    </Space>
                  }
                >
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 12 }}
                    title="自动读取人员主库「雇主责任险 = 见习人员」的员工；已离职自动排除、超过截止月自动止付；见习人员不买雇主责任险。"
                  />
                  <Table
                    rowKey="person_id"
                    size="small"
                    loading={loading}
                    columns={eligibilityColumns}
                    dataSource={eligibilityData?.internship_items ?? []}
                    scroll={{ x: 'max-content' }}
                    pagination={{ pageSize: 10, showTotal: (t) => `共 ${t} 人` }}
                  />
                </Card>

                <Card
                  size="small"
                  title={`线下小语种通勤补贴资格名单 · 月标准额 ¥${eligibilityData?.commute_policy.monthly_amount ?? '500.00'}/月`}
                  extra={
                    <Space wrap>
                      {canManage ? (
                        <Button
                          size="small"
                          icon={<SettingOutlined />}
                          onClick={() => openPolicyModal('COMMUTE_SUBSIDY')}
                        >
                          调整通勤月标准额
                        </Button>
                      ) : null}
                      <Button
                        size="small"
                        icon={<DownloadOutlined />}
                        loading={busyAction === 'commute-export'}
                        onClick={() => void handleExportCommute()}
                      >
                        导出通勤资格名单
                      </Button>
                    </Space>
                  }
                >
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 12 }}
                    title="仅面向日薪制「小语种实习生（线下）」且工作地点为非「线上」的员工（严禁以飞书打卡地点反推；普通线下实习生不纳入）；本台账仅维护资格与月标准额，不做按出勤折算。"
                  />
                  <Table
                    rowKey="person_id"
                    size="small"
                    loading={loading}
                    columns={eligibilityColumns}
                    dataSource={eligibilityData?.commute_items ?? []}
                    scroll={{ x: 'max-content' }}
                    pagination={{ pageSize: 10, showTotal: (t) => `共 ${t} 人` }}
                  />
                </Card>

                <Card
                  size="small"
                  title={`主库岗位与工作地点自相矛盾异常（未核正 ${eligibilityData?.open_anomaly_count ?? 0} 条）`}
                  extra={
                    canManage ? (
                      <Space wrap>
                        <Button
                          size="small"
                          icon={<SyncOutlined />}
                          loading={busyAction === 'scan-anomalies'}
                          onClick={() => void handleScanAnomalies()}
                        >
                          巡检并自动消警
                        </Button>
                        <Button
                          type="primary"
                          danger
                          size="small"
                          icon={<BellOutlined />}
                          loading={busyAction === 'push-anomalies'}
                          disabled={(eligibilityData?.open_anomaly_count ?? 0) === 0}
                          onClick={() => void handlePushAnomalies()}
                        >
                          推送异常通知给人事
                        </Button>
                      </Space>
                    ) : null
                  }
                >
                  <Table
                    rowKey={(rec) =>
                      rec.id > 0 ? String(rec.id) : `${rec.anomaly_kind}-${rec.person_id ?? rec.employee_no}`
                    }
                    size="small"
                    loading={loading}
                    columns={anomalyColumns}
                    dataSource={eligibilityData?.anomalies ?? []}
                    scroll={{ x: 'max-content' }}
                    pagination={{ pageSize: 10 }}
                  />
                </Card>
              </div>
            ) : null}

            {activeTab === 'retention' ? (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                  width: '100%',
                  minWidth: 0,
                }}
              >
                <Alert
                  type={retentionData?.sealed_attendance_available ? 'success' : 'warning'}
                  showIcon
                  title={
                    retentionData?.sealed_attendance_available
                      ? `${month} 月度考勤已锁定，可执行按月累加。当前门槛：累计总出勤（含加班）满 ${retentionData?.policy.threshold_days ?? '50'} 天，达标次月 1 日起按 ¥${retentionData?.policy.monthly_amount ?? '500.00'}/月 自动写入个人薪资档案生效；实习留任转全职当月即取消，离职再入职从 0 重算。`
                      : `${month} 月度考勤尚未在「月度考勤核对」完成锁定；锁定后可在此一键累加当月总出勤（含加班）。`
                  }
                />
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 12,
                    width: '100%',
                    minWidth: 0,
                  }}
                >
                  <Space wrap>
                    <Select
                      allowClear
                      placeholder="按累计状态筛选"
                      style={{ width: 180 }}
                      value={retentionStatus || undefined}
                      onChange={(v) => {
                        const next = v ?? '';
                        setRetentionStatus(next);
                        void refreshRetentionOnly(next, retentionKeyword);
                      }}
                      options={[
                        { value: 'ACCUMULATING', label: '累计中' },
                        { value: 'QUALIFIED_PENDING_NEXT_MONTH', label: '当月达标待次月入档' },
                        { value: 'ACTIVE_IN_PROFILE', label: '档案生效中' },
                        { value: 'CANCELLED_CONVERSION', label: '转全职当月取消' },
                        { value: 'RESIGNED_RESET', label: '离职清零归档' },
                      ]}
                    />
                    <Input.Search
                      allowClear
                      placeholder="搜姓名 / 工号"
                      style={{ width: 220 }}
                      value={retentionSearchInput}
                      onChange={(e) => {
                        const val = e.target.value;
                        setRetentionSearchInput(val);
                        if (!val && retentionKeyword) {
                          setRetentionKeyword('');
                          void refreshRetentionOnly(retentionStatus, '');
                        }
                      }}
                      onSearch={(val) => {
                        setRetentionKeyword(val);
                        void refreshRetentionOnly(retentionStatus, val);
                      }}
                    />
                  </Space>
                  <Space wrap>
                    {canManage ? (
                      <>
                        <Button
                          icon={<SettingOutlined />}
                          onClick={() => openPolicyModal('RETENTION_SUBSIDY')}
                        >
                          调整门槛/标准
                        </Button>
                        <Button
                          icon={<UploadOutlined />}
                          onClick={() => {
                            setLastOpeningBatch(null);
                            setOpeningImportOpen(true);
                          }}
                        >
                          导入期初累计出勤
                        </Button>
                        <Button
                          type="primary"
                          icon={<CheckCircleOutlined />}
                          loading={busyAction === 'retention-sync'}
                          onClick={() => void handleSyncRetentionMonth()}
                        >
                          累加 {month} 已锁定出勤并自动入档
                        </Button>
                      </>
                    ) : null}
                    <Button
                      icon={<DownloadOutlined />}
                      loading={busyAction === 'retention-export'}
                      onClick={() => void handleExportRetention()}
                    >
                      导出当月达标资格清单
                    </Button>
                  </Space>
                </div>
                <Table
                  rowKey="tenure_id"
                  size="small"
                  loading={loading || tabLoading}
                  columns={retentionColumns}
                  dataSource={retentionData?.items ?? []}
                  scroll={{ x: 1740 }}
                  pagination={{ pageSize: 20, showTotal: (t) => `共 ${t} 人` }}
                />
              </div>
            ) : null}

            {activeTab === 'training' ? (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                  width: '100%',
                  minWidth: 0,
                }}
              >
                <Alert
                  type="info"
                  showIcon
                  title={
                    trainingData?.readonly_notice ||
                    '此处仅展示候选人培训补贴应发记录，不修改原记录，不改动锁账状态。'
                  }
                />
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 12,
                    width: '100%',
                    minWidth: 0,
                  }}
                >
                  <Space wrap>
                    <Select
                      allowClear
                      placeholder="按补贴依据筛选"
                      style={{ width: 220 }}
                      value={trainingBasis || undefined}
                      onChange={(v) => {
                        const next = v ?? '';
                        setTrainingBasis(next);
                        void refreshTrainingOnly(next, trainingKeyword);
                      }}
                      options={[
                        { value: 'day_one', label: '培训第1天淘汰/退出' },
                        { value: 'day_two', label: '培训第2天淘汰/退出' },
                        { value: 'day_three', label: '培训第3天淘汰/退出' },
                        { value: 'confirmed_exit', label: '超72小时放弃（人事确认160元）' },
                        { value: 'project_elimination', label: '项目培训淘汰补贴' },
                        { value: 'corrected', label: '人事更正培训补贴' },
                      ]}
                    />
                    <Input.Search
                      allowClear
                      placeholder="搜候选人姓名 / 工号 / 项目"
                      style={{ width: 240 }}
                      value={trainingSearchInput}
                      onChange={(e) => {
                        const val = e.target.value;
                        setTrainingSearchInput(val);
                        if (!val && trainingKeyword) {
                          setTrainingKeyword('');
                          void refreshTrainingOnly(trainingBasis, '');
                        }
                      }}
                      onSearch={(val) => {
                        setTrainingKeyword(val);
                        void refreshTrainingOnly(trainingBasis, val);
                      }}
                    />
                  </Space>
                  <Button
                    icon={<DownloadOutlined />}
                    loading={busyAction === 'training-export'}
                    onClick={() => void handleExportTraining()}
                  >
                    导出培训补贴明细
                  </Button>
                </div>
                <Table
                  rowKey="payable_id"
                  size="small"
                  loading={loading || tabLoading}
                  columns={trainingColumns}
                  dataSource={trainingData?.items ?? []}
                  scroll={{ x: 'max-content' }}
                  pagination={{ pageSize: 20, showTotal: (t) => `共 ${t} 条` }}
                />
              </div>
            ) : null}
          </div>
        </div>
      </ScrollableListPage>

      {/* Policy Config Modal */}
      <Modal
        open={policyModalTarget !== null}
        title={policyModalTarget ? `调整标准配置 · ${policyModalTarget.policy_label}` : '调整标准配置'}
        confirmLoading={busyAction === 'policy'}
        onCancel={() => setPolicyModalTarget(null)}
        onOk={() => void handleSavePolicy()}
        okText="保存配置"
      >
        <Form form={policyForm} layout="vertical">
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item
                name="monthly_amount"
                label="月标准金额（元）"
                rules={[{ required: true, message: '请填写月标准金额' }]}
              >
                <Input placeholder="例如 500.00" />
              </Form.Item>
            </Col>
            {policyModalTarget?.policy_key === 'RETENTION_SUBSIDY' ? (
              <Col span={12}>
                <Form.Item
                  name="threshold_days"
                  label="累计达标门槛（天）"
                  rules={[{ required: true, message: '请填写达标门槛天数' }]}
                >
                  <Input placeholder="默认 50" />
                </Form.Item>
              </Col>
            ) : (
              <Col span={12}>
                <Form.Item name="valid_until_month" label="有效期截止月（留空不限）">
                  <DatePicker picker="month" style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            )}
          </Row>
          {policyModalTarget?.policy_key === 'RETENTION_SUBSIDY' ? (
            <Form.Item name="effective_from_month" label="新标准生效起始月（选填）">
              <DatePicker picker="month" style={{ width: '100%' }} />
            </Form.Item>
          ) : null}
          <Form.Item
            name="reason"
            label="变更原因（必填留痕）"
            rules={[{ required: true, whitespace: true, message: '请填写调整标准的原因' }]}
          >
            <Input.TextArea rows={3} placeholder="说明本次调标依据或制度变更通知" />
          </Form.Item>
        </Form>
      </Modal>

      {/* Special Subsidy Sync Modal */}
      <Modal
        open={specialSyncOpen}
        title="同步飞书专项补贴审批单据"
        confirmLoading={busyAction === 'special-sync'}
        onCancel={() => setSpecialSyncOpen(false)}
        onOk={() => void handleSyncSpecial()}
        okText="立即同步"
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          title={`当前已配置审批码：${(overview?.configured_approval_codes ?? []).join('、') || '未配置'}`}
        />
        <Form form={specialSyncForm} layout="vertical">
          <Form.Item
            name="dateRange"
            label="审批发起日期范围（留空默认同步所选月份前后窗口）"
          >
            <DateRangePicker style={{ width: '100%' }} />
          </Form.Item>
        </Form>
      </Modal>

      {/* Referral Import Modal */}
      <Modal
        open={referralImportOpen}
        title={`导入 ${month} 招聘内推奖励底表`}
        confirmLoading={busyAction === 'referral-import'}
        onCancel={() => setReferralImportOpen(false)}
        onOk={() => void handleImportReferrals()}
        okText="开始导入"
        width={620}
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            title="支持 .xlsx / .csv（最大 10MB），表头需含「员工编号/身份证号」与「内推奖励/金额」；如文件含任何异常行，系统将整批拦截不入库并输出逐行错误明细。"
          />
          <Upload
            beforeUpload={(f) => {
              setReferralImportFile(f);
              return false;
            }}
            maxCount={1}
            accept=".xlsx,.csv"
            fileList={
              referralImportFile
                ? [{ uid: '1', name: referralImportFile.name, status: 'done' }]
                : []
            }
            onRemove={() => setReferralImportFile(null)}
          >
            <Button icon={<UploadOutlined />}>选择内推底表文件</Button>
          </Upload>
          <Input
            placeholder="批次备注（选填）"
            value={referralImportNote}
            onChange={(e) => setReferralImportNote(e.target.value)}
          />
          {lastReferralBatch && lastReferralBatch.error_count > 0 ? (
            <Alert
              type="error"
              showIcon
              title={`发现 ${lastReferralBatch.error_count} 条异常，已整批拦截未入库`}
              description={
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {lastReferralBatch.errors.slice(0, 10).map((e, idx) => (
                    <li key={idx}>
                      第 {String(e.row ?? '?')} 行：{String(e.reason ?? '')}
                    </li>
                  ))}
                </ul>
              }
            />
          ) : null}
        </Space>
      </Modal>

      {/* Retention Opening Import Modal */}
      <Modal
        open={openingImportOpen}
        title="导入日薪实习生期初历史累计出勤天数"
        confirmLoading={busyAction === 'opening-import'}
        onCancel={() => setOpeningImportOpen(false)}
        onOk={() => void handleImportRetentionOpening()}
        okText="开始导入"
        width={620}
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            title="用于导入系统上线前一个月的存量累计出勤天数（支持 .xlsx / .csv，最大 10MB）；表头需含「员工编号/身份证号」与「期初累计出勤天数」。发现异常行将整批拦截不入库。"
          />
          <Form layout="vertical">
            <Form.Item label="期初累计截止月份">
              <DatePicker
                picker="month"
                allowClear={false}
                value={dayjs(openingCutoffMonth, 'YYYY-MM')}
                onChange={(d) => {
                  if (d) setOpeningCutoffMonth(d.format('YYYY-MM'));
                }}
              />
            </Form.Item>
          </Form>
          <Upload
            beforeUpload={(f) => {
              setOpeningImportFile(f);
              return false;
            }}
            maxCount={1}
            accept=".xlsx,.csv"
            fileList={
              openingImportFile
                ? [{ uid: '1', name: openingImportFile.name, status: 'done' }]
                : []
            }
            onRemove={() => setOpeningImportFile(null)}
          >
            <Button icon={<UploadOutlined />}>选择期初累计底表</Button>
          </Upload>
          <Input
            placeholder="导入备注（选填）"
            value={openingImportNote}
            onChange={(e) => setOpeningImportNote(e.target.value)}
          />
          {lastOpeningBatch && lastOpeningBatch.error_count > 0 ? (
            <Alert
              type="error"
              showIcon
              title={`发现 ${lastOpeningBatch.error_count} 条异常，已整批拦截未入库`}
              description={
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {lastOpeningBatch.errors.slice(0, 10).map((e, idx) => (
                    <li key={idx}>
                      第 {String(e.row ?? '?')} 行：{String(e.reason ?? '')}
                    </li>
                  ))}
                </ul>
              }
            />
          ) : null}
        </Space>
      </Modal>

      {/* Resolve Anomaly Modal */}
      <Modal
        open={resolveAnomalyTarget !== null}
        title="标记补贴资格矛盾异常已核正"
        confirmLoading={busyAction === 'resolve-anomaly'}
        onCancel={() => setResolveAnomalyTarget(null)}
        onOk={() => void handleResolveAnomaly()}
        okText="确认标记"
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Text>{resolveAnomalyTarget?.summary}</Text>
          <Input.TextArea
            rows={3}
            placeholder="请填写已完成的核正动作（如：已走地点变更审批并同步人员主库）"
            value={resolveNote}
            onChange={(e) => setResolveNote(e.target.value)}
          />
        </Space>
      </Modal>

      {/* Retention Person Detail Drawer */}
      <Drawer
        open={retentionDetailOpen}
        title={
          retentionDetail
            ? `稳岗累计出勤明细 · ${retentionDetail.person_name}（${retentionDetail.employee_no || '无工号'}）`
            : '稳岗累计出勤明细'
        }
        size="min(960px, 100vw)"
        onClose={() => setRetentionDetailOpen(false)}
      >
        {retentionDetailError ? (
          <Alert type="error" showIcon title={retentionDetailError} />
        ) : retentionDetailLoading ? (
          <Text type="secondary">正在加载员工稳岗累计明细...</Text>
        ) : retentionDetail ? (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="部门">{retentionDetail.department_name || '—'}</Descriptions.Item>
              <Descriptions.Item label="岗位">{retentionDetail.position_name || '—'}</Descriptions.Item>
              <Descriptions.Item label="工作地点">{retentionDetail.work_location_name || '—'}</Descriptions.Item>
              <Descriptions.Item label="在职状态">{retentionDetail.employment_status_label}</Descriptions.Item>
              <Descriptions.Item label="薪资档案稳岗状态">
                {retentionDetail.profile_retention_active === true
                  ? `已生效（¥${retentionDetail.profile_retention_amount ?? '500.00'}/月，自 ${retentionDetail.profile_retention_effective_month ?? '—'} 起）`
                  : retentionDetail.profile_retention_active === false
                    ? `未生效/已取消${retentionDetail.profile_retention_cancelled_month ? `（取消月 ${retentionDetail.profile_retention_cancelled_month}）` : ''}`
                    : '尚未建立个人薪资档案'}
              </Descriptions.Item>
              <Descriptions.Item label="历史任职段数">{retentionDetail.tenures.length} 段</Descriptions.Item>
            </Descriptions>

            {retentionDetail.tenures.map((t) => (
              <Card
                key={t.tenure_id}
                size="small"
                title={
                  <Space>
                    <Title level={5} style={{ margin: 0 }}>
                      第 {t.tenure_seq} 段任职
                    </Title>
                    <Tag color={RETENTION_STATUS_COLORS[t.status] ?? 'default'}>{t.status_label}</Tag>
                    {t.is_current ? <Tag color="blue">当前段</Tag> : <Tag>历史归档</Tag>}
                  </Space>
                }
              >
                <Descriptions size="small" column={3} style={{ marginBottom: 12 }}>
                  <Descriptions.Item label="期初累计">{t.opening_days} 天</Descriptions.Item>
                  <Descriptions.Item label="当前累计">{t.cumulative_days} / {t.threshold_days} 天</Descriptions.Item>
                  <Descriptions.Item label="月标准">¥{t.monthly_standard}</Descriptions.Item>
                  <Descriptions.Item label="首次达标月">{t.qualified_month || '—'}</Descriptions.Item>
                  <Descriptions.Item label="次月入档生效月">{t.effective_month || '—'}</Descriptions.Item>
                  <Descriptions.Item label="终止/归档月">{t.terminated_month || '—'}</Descriptions.Item>
                </Descriptions>
                {t.termination_reason ? (
                  <Alert
                    type="warning"
                    showIcon
                    style={{ marginBottom: 12 }}
                    title={t.termination_reason}
                  />
                ) : null}
                <Table
                  rowKey="id"
                  size="small"
                  pagination={false}
                  scroll={{ x: 960 }}
                  dataSource={t.logs}
                  columns={[
                    { title: '月份', dataIndex: 'month', width: 90 },
                    { title: '来源', dataIndex: 'source_kind_label', width: 160 },
                    { title: '薪资线路', dataIndex: 'salary_line_label', width: 100 },
                    {
                      title: <span style={{ whiteSpace: 'nowrap' }}>当月总出勤（含加班）</span>,
                      dataIndex: 'monthly_days',
                      width: 165,
                      align: 'right',
                    },
                    { title: '累加前', dataIndex: 'cumulative_before', width: 85, align: 'right' },
                    { title: '累加后', dataIndex: 'cumulative_after', width: 85, align: 'right' },
                    {
                      title: '达标节点',
                      dataIndex: 'triggered_qualified',
                      width: 95,
                      render: (v) => (v ? <Tag color="gold">首次达标</Tag> : '—'),
                    },
                    {
                      title: '说明',
                      dataIndex: 'note',
                      width: 180,
                      render: (v) => <ClampedCellText text={v || '—'} />,
                    },
                  ]}
                />
              </Card>
            ))}
          </Space>
        ) : null}
      </Drawer>
    </>
  );
}
