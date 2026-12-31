import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Col,
  Descriptions,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Row,
  Segmented,
  Select,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
  Upload,
  message,
} from 'antd';
import type { UploadFile } from 'antd/es/upload/interface';
import dayjs from 'dayjs';
import {
  BellOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  DownloadOutlined,
  FileTextOutlined,
  HistoryOutlined,
  InboxOutlined,
  PlusOutlined,
  ReloadOutlined,
  SafetyOutlined,
  SendOutlined,
  SyncOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { ClampedCellText, DatePicker, ScrollableListPage } from '@mmos/ui';
import { formatPayrollYuan } from './presentation';
import { payrollApi, type PayrollSensitiveRevealOut } from './api';
import {
  socialSecurityApi,
  triggerSocialCsvDownload,
  type SocialChangeTaskListOut,
  type SocialChangeTaskOut,
  type SocialFileOverride,
  type SocialImportPreviewOut,
  type SocialPaymentsLedgerOut,
  type SocialReconciliationAlertOut,
  type SocialSecurityOverviewOut,
  type SocialSecurityPersonOptionOut,
  type SocialSecurityProfileListOut,
  type SocialSecurityProfileOut,
  type StopReminderOverviewOut,
} from './socialSecurityApi';

type Props = {
  search?: string;
};

type MainTab = 'profiles' | 'tasks' | 'payments';
type PaymentSubTab = 'summaries' | 'alerts' | 'overdue' | 'tax_receipts';

const PROFILE_STATUS_OPTIONS = [
  { value: 'UNINSURED', label: '未参保' },
  { value: 'PENDING_ADD', label: '待增员' },
  { value: 'INSURED', label: '在保' },
  { value: 'DEFERRED', label: '暂缓参保（待补缴）' },
  { value: 'PENDING_REMOVE', label: '待减员' },
  { value: 'STOPPED', label: '已停保' },
  { value: 'EXCEPTION', label: '异常' },
];

const PROFILE_STATUS_COLORS: Record<string, string> = {
  UNINSURED: 'default',
  PENDING_ADD: 'processing',
  INSURED: 'green',
  DEFERRED: 'gold',
  PENDING_REMOVE: 'orange',
  STOPPED: 'default',
  EXCEPTION: 'red',
};

const TASK_STATUS_COLORS: Record<string, string> = {
  PENDING: 'gold',
  SUBMITTED: 'blue',
  SUCCEEDED: 'green',
  FAILED: 'red',
};

const INSURANCE_OPTIONS = [
  { value: 'PENSION', label: '养老保险' },
  { value: 'MEDICAL', label: '基本医疗保险' },
  { value: 'LARGE_MEDICAL', label: '大额医疗互助' },
  { value: 'UNEMPLOYMENT', label: '失业保险' },
  { value: 'INJURY', label: '工伤保险' },
];

const PAYER_SIDE_OPTIONS = [
  { value: 'PERSONAL', label: '个人缴纳' },
  { value: 'COMPANY', label: '单位缴纳' },
];

const ALERT_KIND_LABELS: Record<string, string> = {
  INSURED_MISSING_PAYMENT: '在保漏缴',
  STOPPED_OR_UNENROLLED_OVERPAID: '停保/不在册多缴',
  NAME_MISMATCH: '姓名与主库不符',
  IDENTITY_OR_DUPLICATE: '身份证异常或重复明细',
  AMOUNT_FLUCTUATION: '金额较上月异常波动',
};

function currentYearMonth(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

function parseSearchPatch(search?: string): { month?: string; tab?: MainTab; q?: string } {
  const qs = new URLSearchParams(search || '');
  const rawMonth = qs.get('month') || '';
  const month = /^[0-9]{4}-(0[1-9]|1[0-2])$/.test(rawMonth) ? rawMonth : undefined;
  const rawTab = qs.get('tab') || '';
  const tab: MainTab | undefined =
    rawTab === 'tasks' || rawTab === 'payments' || rawTab === 'profiles' ? rawTab : undefined;
  const rawQ = (qs.get('search') || '').trim();
  return { month, tab, q: rawQ || undefined };
}

function parseInitialParams(search?: string): { month: string; tab: MainTab; q: string } {
  const patch = parseSearchPatch(search);
  return {
    month: patch.month ?? currentYearMonth(),
    tab: patch.tab ?? 'profiles',
    q: patch.q ?? '',
  };
}

const MONTH_FORMAT_REGEX = /^\d{4}-(0[1-9]|1[0-2])$/;

function getErrMsg(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message;
  if (typeof err === 'string' && err) return err;
  return fallback;
}

export default function SocialSecurityWorkbenchPage({ search }: Props) {
  const initial = useMemo(() => parseInitialParams(search), [search]);
  const [month, setMonth] = useState(initial.month);
  const [entityId, setEntityId] = useState<number | undefined>(undefined);
  const [activeTab, setActiveTab] = useState<MainTab>(initial.tab);
  const [paymentSubTab, setPaymentSubTab] = useState<PaymentSubTab>('summaries');

  // 概览与核心数据状态
  const [overview, setOverview] = useState<SocialSecurityOverviewOut | null>(null);
  const [overviewError, setOverviewError] = useState<string | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(false);

  // Tab 1: 参保档案（带 250ms 搜索防抖）
  const [profilesData, setProfilesData] = useState<SocialSecurityProfileListOut | null>(null);
  const [profilesLoading, setProfilesLoading] = useState(false);
  const [profileCityFilter, setProfileCityFilter] = useState<string>('');
  const [debouncedProfileCity, setDebouncedProfileCity] = useState<string>('');
  const [profileStatusFilter, setProfileStatusFilter] = useState<string | undefined>(undefined);
  const [profileSearch, setProfileSearch] = useState(initial.q);
  const [debouncedProfileSearch, setDebouncedProfileSearch] = useState(initial.q);
  const [revealTarget, setRevealTarget] = useState<SocialSecurityProfileOut | null>(null);
  const [revealReason, setRevealReason] = useState('');
  const [revealBusy, setRevealBusy] = useState(false);
  const [revealError, setRevealError] = useState<string | null>(null);
  const [revealedId, setRevealedId] = useState<{ personId: number; data: PayrollSensitiveRevealOut } | null>(null);
  const revealSeqRef = useRef(0);
  const revealCtrlRef = useRef<AbortController | null>(null);
  const closeRevealModal = useCallback(() => {
    revealSeqRef.current += 1;
    revealCtrlRef.current?.abort();
    revealCtrlRef.current = null;
    setRevealTarget(null);
    setRevealReason('');
    setRevealError(null);
    setRevealedId(null);
    setRevealBusy(false);
  }, []);
  const [profileModalOpen, setProfileModalOpen] = useState(false);
  const [editingProfile, setEditingProfile] = useState<SocialSecurityProfileOut | null>(null);
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileForm] = Form.useForm();
  const [historyDrawerProfile, setHistoryDrawerProfile] = useState<SocialSecurityProfileOut | null>(
    null,
  );
  const [personOptions, setPersonOptions] = useState<SocialSecurityPersonOptionOut[]>([]);
  const [selectedPersonOption, setSelectedPersonOption] =
    useState<SocialSecurityPersonOptionOut | null>(null);
  const [personSearchLoading, setPersonSearchLoading] = useState(false);

  // Tab 2: 两轮增减员与回执
  const [tasksData, setTasksData] = useState<SocialChangeTaskListOut | null>(null);
  const [tasksLoading, setTasksLoading] = useState(false);
  const [taskRoundFilter, setTaskRoundFilter] = useState<string | undefined>(undefined);
  const [taskStatusFilter, setTaskStatusFilter] = useState<string | undefined>(undefined);
  const [stopReminderData, setStopReminderData] = useState<StopReminderOverviewOut | null>(null);
  const [stopReminderModalOpen, setStopReminderModalOpen] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [plaintextExportOpen, setPlaintextExportOpen] = useState(false);
  const [plaintextExportReason, setPlaintextExportReason] = useState('');

  // 回执确认弹窗
  const [completeTaskTarget, setCompleteTaskTarget] = useState<SocialChangeTaskOut | null>(null);
  const [receiptFileList, setReceiptFileList] = useState<UploadFile[]>([]);
  const [completeEffMonth, setCompleteEffMonth] = useState('');
  const [completeNote, setCompleteNote] = useState('');
  const [completeError, setCompleteError] = useState<string | null>(null);

  // 失败登记弹窗
  const [failTaskTarget, setFailTaskTarget] = useState<SocialChangeTaskOut | null>(null);
  const [failReason, setFailReason] = useState('');
  const [failNote, setFailNote] = useState('');
  const [failError, setFailError] = useState<string | null>(null);

  // Tab 3: 实缴批量导入与对账
  const [ledgerData, setLedgerData] = useState<SocialPaymentsLedgerOut | null>(null);
  const [ledgerLoading, setLedgerLoading] = useState(false);
  const [alertKindFilter, setAlertKindFilter] = useState<string | undefined>(undefined);
  const [importEntityId, setImportEntityId] = useState<number | undefined>(undefined);
  const [importFiles, setImportFiles] = useState<UploadFile[]>([]);
  const [fileOverrides, setFileOverrides] = useState<Record<string, SocialFileOverride>>({});
  const previewVersion = useRef(0);
  const [previewDirty, setPreviewDirty] = useState(false);
  const [importNote, setImportNote] = useState('');
  const [importPreview, setImportPreview] = useState<SocialImportPreviewOut | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [importBusy, setImportBusy] = useState(false);
  const resetImportPreview = () => {
    previewVersion.current++;
    setImportPreview(null);
    setPreviewDirty(false);
    setImportError(null);
  };

  // 预警关闭弹窗
  const [resolveAlertTarget, setResolveAlertTarget] =
    useState<SocialReconciliationAlertOut | null>(null);
  const [resolveAlertNote, setResolveAlertNote] = useState('');
  const [resolveAlertError, setResolveAlertError] = useState<string | null>(null);

  // P1-9: 响应通知中心深链跳转（已在页面内再次触发不同 ?month=...&tab=... 时同步切换）
  const prevSearchRef = useRef<string | undefined>(search);
  useEffect(() => {
    if (prevSearchRef.current === search) return;
    prevSearchRef.current = search;
    const patch = parseSearchPatch(search);
    const timer = window.setTimeout(() => {
      if (patch.month) {
        closeRevealModal();
        setMonth(patch.month);
        resetImportPreview();
      }
      if (patch.tab) {
        if (patch.tab !== 'profiles') {
          closeRevealModal();
        }
        setActiveTab(patch.tab);
      }
      if (patch.q !== undefined) {
        closeRevealModal();
        setProfileSearch(patch.q);
        setDebouncedProfileSearch(patch.q);
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, [search, closeRevealModal]);

  // AbortController 与防抖定时器引用
  const overviewCtrlRef = useRef<AbortController | null>(null);
  const profilesCtrlRef = useRef<AbortController | null>(null);
  const tasksCtrlRef = useRef<AbortController | null>(null);
  const ledgerCtrlRef = useRef<AbortController | null>(null);
  const personCtrlRef = useRef<AbortController | null>(null);
  const personSearchTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      overviewCtrlRef.current?.abort();
      profilesCtrlRef.current?.abort();
      tasksCtrlRef.current?.abort();
      ledgerCtrlRef.current?.abort();
      personCtrlRef.current?.abort();
      if (personSearchTimerRef.current !== null) {
        window.clearTimeout(personSearchTimerRef.current);
      }
      revealSeqRef.current += 1;
      revealCtrlRef.current?.abort();
      revealCtrlRef.current = null;
    };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedProfileSearch(profileSearch);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [profileSearch]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedProfileCity(profileCityFilter);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [profileCityFilter]);

  const canManage = overview?.capabilities.can_manage === true;
  const canExportSensitive = overview?.capabilities.can_export_sensitive === true;
  const entities = useMemo(() => overview?.entities ?? [], [overview]);

  const loadOverview = useCallback(async () => {
    overviewCtrlRef.current?.abort();
    const ctrl = new AbortController();
    overviewCtrlRef.current = ctrl;
    setOverviewLoading(true);
    setOverviewError(null);
    try {
      const res = await socialSecurityApi.overview(
        { month, ...(entityId ? { entity_id: entityId } : {}) },
        ctrl.signal,
      );
      if (ctrl.signal.aborted) return;
      setOverview(res);
      setImportEntityId(prev => prev ?? res.entities.find(e => e.is_enabled)?.id ?? res.entities[0]?.id);
    } catch (err) {
      if (!ctrl.signal.aborted) {
        setOverviewError(getErrMsg(err, '加载五险总览失败'));
      }
    } finally {
      if (!ctrl.signal.aborted) setOverviewLoading(false);
    }
  }, [month, entityId]);

  const loadProfiles = useCallback(async () => {
    profilesCtrlRef.current?.abort();
    const ctrl = new AbortController();
    profilesCtrlRef.current = ctrl;
    setProfilesLoading(true);
    try {
      const res = await socialSecurityApi.profiles(
        {
          ...(entityId ? { entity_id: entityId } : {}),
          ...(debouncedProfileCity.trim() ? { city: debouncedProfileCity.trim() } : {}),
          ...(profileStatusFilter ? { status: profileStatusFilter } : {}),
          ...(debouncedProfileSearch.trim() ? { search: debouncedProfileSearch.trim() } : {}),
        },
        ctrl.signal,
      );
      if (!ctrl.signal.aborted) setProfilesData(res);
    } catch (err) {
      if (!ctrl.signal.aborted) {
        message.error(getErrMsg(err, '加载五险参保档案失败'));
      }
    } finally {
      if (!ctrl.signal.aborted) setProfilesLoading(false);
    }
  }, [entityId, debouncedProfileCity, profileStatusFilter, debouncedProfileSearch]);

  const taskQuery = useMemo(
    () => ({
      month,
      ...(entityId ? { entity_id: entityId } : {}),
      ...(taskRoundFilter ? { batch_round: taskRoundFilter } : {}),
      ...(taskStatusFilter ? { status: taskStatusFilter } : {}),
    }),
    [month, entityId, taskRoundFilter, taskStatusFilter],
  );
  const activeTaskQuery = useRef(taskQuery);
  useLayoutEffect(() => {
    activeTaskQuery.current = taskQuery;
    return () => tasksCtrlRef.current?.abort();
  }, [taskQuery]);

  const loadTasks = useCallback(async () => {
    if (activeTaskQuery.current !== taskQuery) return;
    tasksCtrlRef.current?.abort();
    const ctrl = new AbortController();
    tasksCtrlRef.current = ctrl;
    setTasksLoading(true);
    setTasksData(null);
    setStopReminderData(null);
    try {
      const [tasksRes, remRes] = await Promise.all([
        socialSecurityApi.tasks(taskQuery, ctrl.signal),
        socialSecurityApi.stopReminders(month, ctrl.signal).catch(() => null),
      ]);
      if (ctrl.signal.aborted) return;
      setTasksData(tasksRes);
      setStopReminderData(remRes);
    } catch (err) {
      if (!ctrl.signal.aborted) {
        message.error(getErrMsg(err, '加载两轮增减员待办失败'));
      }
    } finally {
      if (!ctrl.signal.aborted) setTasksLoading(false);
    }
  }, [month, taskQuery]);

  const loadLedger = useCallback(async () => {
    ledgerCtrlRef.current?.abort();
    const ctrl = new AbortController();
    ledgerCtrlRef.current = ctrl;
    setLedgerLoading(true);
    try {
      const res = await socialSecurityApi.paymentsLedger(
        {
          fee_month: month,
          ...(entityId ? { entity_id: entityId } : {}),
          ...(alertKindFilter ? { alert_kind: alertKindFilter } : {}),
        },
        ctrl.signal,
      );
      if (!ctrl.signal.aborted) setLedgerData(res);
    } catch (err) {
      if (!ctrl.signal.aborted) {
        message.error(getErrMsg(err, '加载五险实缴与对账台账失败'));
      }
    } finally {
      if (!ctrl.signal.aborted) setLedgerLoading(false);
    }
  }, [month, entityId, alertKindFilter]);

  const refreshAll = useCallback(() => {
    void loadOverview();
    if (activeTab === 'profiles') void loadProfiles();
    if (activeTab === 'tasks') void loadTasks();
    if (activeTab === 'payments') void loadLedger();
  }, [activeTab, loadOverview, loadProfiles, loadTasks, loadLedger]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadOverview();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [loadOverview]);

  useEffect(() => {
    if (activeTab !== 'profiles') return;
    const timer = window.setTimeout(() => {
      void loadProfiles();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [activeTab, loadProfiles]);

  useEffect(() => {
    if (activeTab !== 'tasks') return;
    const timer = window.setTimeout(() => {
      setCompleteTaskTarget(null);
      setFailTaskTarget(null);
      setStopReminderModalOpen(false);
      void loadTasks();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [activeTab, loadTasks]);

  useEffect(() => {
    if (activeTab !== 'payments') return;
    const timer = window.setTimeout(() => {
      void loadLedger();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [activeTab, loadLedger]);

  // 员工远程搜索（250ms 防抖 + 始终保留已选选项，防搜索刷新后回显变 ID）
  const searchPeople = useCallback(async (keyword: string) => {
    personCtrlRef.current?.abort();
    const ctrl = new AbortController();
    personCtrlRef.current = ctrl;
    setPersonSearchLoading(true);
    try {
      const res = await socialSecurityApi.personOptions(keyword, 50, ctrl.signal);
      if (!ctrl.signal.aborted) setPersonOptions(res.items);
    } catch (err) {
      if (!ctrl.signal.aborted) {
        message.error(getErrMsg(err, '加载员工下拉列表失败'));
      }
    } finally {
      if (!ctrl.signal.aborted) setPersonSearchLoading(false);
    }
  }, []);

  const schedulePersonSearch = useCallback(
    (keyword: string) => {
      if (personSearchTimerRef.current !== null) {
        window.clearTimeout(personSearchTimerRef.current);
      }
      personSearchTimerRef.current = window.setTimeout(() => {
        personSearchTimerRef.current = null;
        void searchPeople(keyword);
      }, 250);
    },
    [searchPeople],
  );

  const handleTabChange = useCallback(
    (nextTab: string) => {
      profilesCtrlRef.current?.abort();
      tasksCtrlRef.current?.abort();
      ledgerCtrlRef.current?.abort();
      if (nextTab !== 'profiles') {
        closeRevealModal();
      }
      setActiveTab(nextTab as MainTab);
    },
    [closeRevealModal],
  );

  const mergedPersonOptions = useMemo(() => {
    const map = new Map<number, SocialSecurityPersonOptionOut>();
    if (selectedPersonOption) {
      map.set(selectedPersonOption.person_id, selectedPersonOption);
    }
    for (const item of personOptions) {
      map.set(item.person_id, item);
    }
    return Array.from(map.values());
  }, [personOptions, selectedPersonOption]);

  // 打开新建/编辑档案弹窗
  const openCreateProfileModal = () => {
    setEditingProfile(null);
    setSelectedPersonOption(null);
    profileForm.resetFields();
    const defaultEnt = entities.find(e => e.is_enabled)?.id;
    profileForm.setFieldsValue({
      payroll_entity_id: entityId ?? defaultEnt,
      city: '重庆',
      contribution_base: 0,
      status: 'UNINSURED',
      manual_enrolled: false,
      base_effective_month: month,
    });
    setProfileModalOpen(true);
    void searchPeople('');
  };

  const openEditProfileModal = (row: SocialSecurityProfileOut) => {
    setEditingProfile(row);
    setSelectedPersonOption({
      person_id: row.person_id,
      employee_no: row.employee_no,
      person_name: row.person_name,
      employment_type: row.employment_type,
      employment_status: row.employment_status,
      hire_date: row.hire_date,
      has_social_profile: true,
      default_entity_id: row.payroll_entity_id,
      default_entity_name: row.payroll_entity_name,
    });
    profileForm.setFieldsValue({
      person_id: row.person_id,
      payroll_entity_id: row.payroll_entity_id,
      city: row.city,
      agency: row.agency,
      start_month: row.start_month || undefined,
      stop_month: row.stop_month || undefined,
      contribution_base: Number(row.contribution_base),
      base_effective_month: month,
      base_change_reason: '',
      status: row.status,
      manual_enrolled: row.manual_enrolled,
      defer_or_proxy_note: row.defer_or_proxy_note,
    });
    setProfileModalOpen(true);
  };

  const handleSaveProfile = async () => {
    let values: Record<string, unknown>;
    try {
      values = await profileForm.validateFields();
    } catch {
      return;
    }
    setProfileSaving(true);
    try {
      await socialSecurityApi.saveProfile({
        person_id: Number(values.person_id),
        payroll_entity_id: Number(values.payroll_entity_id),
        city: String(values.city || '').trim(),
        agency: String(values.agency || '').trim(),
        start_month: values.start_month ? String(values.start_month).trim() : null,
        stop_month: values.stop_month ? String(values.stop_month).trim() : null,
        contribution_base: Number(values.contribution_base ?? 0),
        base_effective_month: values.base_effective_month
          ? String(values.base_effective_month).trim()
          : null,
        base_change_reason: String(values.base_change_reason || '').trim(),
        status: values.status ? String(values.status) : null,
        manual_enrolled: Boolean(values.manual_enrolled),
        defer_or_proxy_note: String(values.defer_or_proxy_note || '').trim(),
        version: editingProfile?.version ?? null,
      });
      message.success(editingProfile ? '五险参保档案已更新' : '五险参保档案已创建');
      setProfileModalOpen(false);
      void loadOverview();
      void loadProfiles();
    } catch (err) {
      message.error(getErrMsg(err, '保存五险参保档案失败'));
    } finally {
      setProfileSaving(false);
    }
  };

  // Tab 2 操作：同步两轮待办 / 合并至次月 / 标记已提交 / 回执办结 / 登记失败 / 导出申报表 / 推送停保提醒
  const handleSyncTasks = async () => {
    setActionBusy(true);
    try {
      const res = await socialSecurityApi.syncTasks(month, entityId);
      message.success(
        `同步完成：新增 ${res.created_count} 条待办（上半月 ${res.first_half_created} / 下半月 ${res.second_half_created} / 减员 ${res.remove_created} / 转主体 ${res.entity_transfer_created}），已存在 ${res.existing_count} 条`,
      );
      void loadOverview();
      void loadTasks();
    } catch (err) {
      message.error(getErrMsg(err, '同步增减员待办失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const executeMergeNextMonth = async () => {
    setActionBusy(true);
    try {
      const res = await socialSecurityApi.mergeNextMonth(month, []);
      if (res.merged_count === 0) {
        message.info(`${res.source_month} 当前没有待合并的下半月增员任务`);
      } else {
        message.success(`已将 ${res.merged_count} 条下半月增员任务合并至 ${res.target_month} 上半月`);
      }
      void loadOverview();
      void loadTasks();
    } catch (err) {
      message.error(getErrMsg(err, '合并至次月上半月失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const handleMergeNextMonth = () => {
    Modal.confirm({
      title: `确认将 ${month} 下半月增员任务合并至次月上半月？`,
      content:
        '合并后，当月下半月待办将被标记为「已合并至次月上半月」并锁定不可直接办结，由次月上半月批次统一办理与上传回执。',
      okText: '确认合并',
      cancelText: '取消',
      onOk: executeMergeNextMonth,
    });
  };

  const handleSubmitTask = async (task: SocialChangeTaskOut) => {
    if (task.month !== month || tasksLoading) return;
    setActionBusy(true);
    try {
      await socialSecurityApi.submitTask(task.id, task.version, '已提交社保申报系统');
      message.success(`已将「${task.person_name}」标记为已提交`);
      void loadOverview();
      void loadTasks();
    } catch (err) {
      message.error(getErrMsg(err, '标记已提交失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const openCompleteModal = (task: SocialChangeTaskOut) => {
    setCompleteTaskTarget(task);
    setReceiptFileList([]);
    setCompleteEffMonth(task.effective_month || task.month);
    setCompleteNote('');
    setCompleteError(null);
  };

  const handleCompleteTask = async () => {
    if (!completeTaskTarget || completeTaskTarget.month !== month) return;
    const rawFile = receiptFileList[0]?.originFileObj;
    if (!rawFile) {
      setCompleteError('请先上传社保办理回执凭证（PDF 或图片）后再确认办结');
      return;
    }
    const effTrim = completeEffMonth.trim();
    if (effTrim && !MONTH_FORMAT_REGEX.test(effTrim)) {
      setCompleteError('生效月份格式须为 YYYY-MM（例如 2026-11）');
      return;
    }
    setActionBusy(true);
    setCompleteError(null);
    try {
      await socialSecurityApi.completeTask(completeTaskTarget.id, {
        version: completeTaskTarget.version,
        receipt: rawFile,
        effective_month: effTrim || undefined,
        note: completeNote.trim(),
      });
      message.success(`已上传回执并确认办结「${completeTaskTarget.person_name}」`);
      setCompleteTaskTarget(null);
      void loadOverview();
      void loadTasks();
      void loadProfiles();
    } catch (err) {
      setCompleteError(getErrMsg(err, '上传回执确认办结失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const openFailModal = (task: SocialChangeTaskOut) => {
    setFailTaskTarget(task);
    setFailReason('');
    setFailNote('');
    setFailError(null);
  };

  const handleFailTask = async () => {
    if (!failTaskTarget || failTaskTarget.month !== month) return;
    if (!failReason.trim()) {
      setFailError('请填写办理失败原因');
      return;
    }
    setActionBusy(true);
    setFailError(null);
    try {
      await socialSecurityApi.failTask(
        failTaskTarget.id,
        failTaskTarget.version,
        failReason.trim(),
        failNote.trim(),
      );
      message.warning(`已登记「${failTaskTarget.person_name}」办理失败，参保档案已标为异常`);
      setFailTaskTarget(null);
      void loadOverview();
      void loadTasks();
      void loadProfiles();
    } catch (err) {
      setFailError(getErrMsg(err, '登记办理失败出错'));
    } finally {
      setActionBusy(false);
    }
  };

  const handleExportTasks = async (includePlaintext: boolean, reason = '') => {
    setActionBusy(true);
    try {
      const res = await socialSecurityApi.exportTasksCsv({
        month,
        ...(entityId ? { entity_id: entityId } : {}),
        ...(taskRoundFilter ? { batch_round: taskRoundFilter } : {}),
        include_plaintext_id: includePlaintext,
        ...(reason.trim() ? { reason: reason.trim() } : {}),
      });
      triggerSocialCsvDownload(res.filename, res.content_csv);
      message.success(`已导出 ${res.row_count} 条申报名单（审计 #${res.audit_log_id}）`);
      if (includePlaintext) {
        setPlaintextExportOpen(false);
        setPlaintextExportReason('');
      }
    } catch (err) {
      message.error(getErrMsg(err, '导出申报 CSV 失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const handlePushStopReminders = async () => {
    setActionBusy(true);
    try {
      const res = await socialSecurityApi.pushStopReminders(month);
      message.success(`已向 ${res.recipient_count} 位负责人推送停保强预警（${res.pending_count} 人未停保）`);
    } catch (err) {
      message.error(getErrMsg(err, '推送停保提醒失败'));
    } finally {
      setActionBusy(false);
    }
  };

  // Tab 3 操作：混合多文件预检 / 覆盖标签重检 / 确认入库 / 重跑对账 / 关闭预警 / 推送预警 / 导出
  const getRawUploadFiles = (): File[] =>
    importFiles
      .map(f => f.originFileObj)
      .filter((f): f is NonNullable<UploadFile['originFileObj']> => Boolean(f));

  const runPreviewImport = async (overridesMap: Record<string, SocialFileOverride> = fileOverrides) => {
    const rawFiles = getRawUploadFiles();
    if (!importEntityId) {
      setImportError('请先选择本次实缴归属的参保主体');
      return;
    }
    if (rawFiles.length === 0) {
      setImportError('请先选择至少 1 个 .xls 或 .xlsx 实缴明细或税票文件');
      return;
    }
    const version = ++previewVersion.current;
    setImportBusy(true);
    setImportPreview(null);
    setImportError(null);
    try {
      const res = await socialSecurityApi.previewPaymentsImport(
        importEntityId,
        month,
        rawFiles,
        overridesMap,
      );
      if (version !== previewVersion.current) return;
      setImportPreview(res);
      setPreviewDirty(false);
      if (res.error_count > 0) {
        message.warning(`预检发现 ${res.error_count} 处待处理项，请按提示修正或补充成都文件标签`);
      } else {
        message.success(
          `预检通过：新增明细 ${res.new_detail_rows} 条，跳过重复 ${res.skipped_duplicate_rows} 条，税票 ${res.tax_receipt_count} 条`,
        );
      }
    } catch (err) {
      if (version !== previewVersion.current) return;
      setImportError(getErrMsg(err, '预检实缴文件失败'));
    } finally {
      setImportBusy(false);
    }
  };

  const handleConfirmImport = async () => {
    const rawFiles = getRawUploadFiles();
    if (
      !importEntityId || !rawFiles.length || importBusy || previewDirty ||
      !importPreview?.can_confirm || importPreview.default_month !== month ||
      importPreview.payroll_entity_id !== importEntityId
    ) return;
    setImportBusy(true);
    setImportError(null);
    try {
      const res = await socialSecurityApi.confirmPaymentsImport(
        importEntityId,
        month,
        rawFiles,
        fileOverrides,
        importNote,
      );
      message.success(
        `入库成功（批次 #${res.batch.id}）：新增 ${res.batch.imported_detail_rows} 条明细、${res.batch.tax_receipt_count} 条税票，生成/更新 ${res.reconciled_alert_count} 条预警`,
      );
      setImportFiles([]);
      setFileOverrides({});
      resetImportPreview();
      setImportNote('');
      void loadOverview();
      void loadLedger();
    } catch (err) {
      setImportError(getErrMsg(err, '确认入库失败'));
    } finally {
      setImportBusy(false);
    }
  };

  const updateFileOverride = (filename: string, patch: Partial<SocialFileOverride>) => {
    previewVersion.current++;
    setFileOverrides(prev => {
      const next = { ...prev, [filename]: { ...(prev[filename] || {}), ...patch } };
      return next;
    });
    setPreviewDirty(true);
  };

  const handleReconcile = async () => {
    setActionBusy(true);
    try {
      const res = await socialSecurityApi.reconcile(month, entityId);
      message.success(
        `对账完成：核对 ${res.summary_count} 人，未处理预警 ${res.open_alert_count} 条，离职逾期费用 ${res.overdue_expense_count} 人`,
      );
      void loadOverview();
      void loadLedger();
    } catch (err) {
      message.error(getErrMsg(err, '重跑对账失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const handleResolveAlert = async () => {
    if (!resolveAlertTarget) return;
    if (!resolveAlertNote.trim()) {
      setResolveAlertError('请填写核验处理说明');
      return;
    }
    setActionBusy(true);
    setResolveAlertError(null);
    try {
      await socialSecurityApi.resolveAlert(resolveAlertTarget.id, resolveAlertNote.trim());
      message.success('已核验关闭该预警');
      setResolveAlertTarget(null);
      setResolveAlertNote('');
      void loadOverview();
      void loadLedger();
    } catch (err) {
      setResolveAlertError(getErrMsg(err, '关闭预警失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const handlePushAlerts = async () => {
    setActionBusy(true);
    try {
      const res = await socialSecurityApi.pushAlerts(month, entityId);
      message.success(`已向 ${res.recipient_count} 位负责人推送 ${res.open_alert_count} 条对账异常通知`);
    } catch (err) {
      message.error(getErrMsg(err, '推送对账异常失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const handleExportLedger = async () => {
    setActionBusy(true);
    try {
      const res = await socialSecurityApi.exportLedgerCsv(month, entityId);
      triggerSocialCsvDownload(res.filename, res.content_csv);
      message.success(`已导出 ${res.row_count} 人五险月度实缴汇总（审计 #${res.audit_log_id}）`);
    } catch (err) {
      message.error(getErrMsg(err, '导出月度台账失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const handleExportOverdue = async () => {
    setActionBusy(true);
    try {
      const res = await socialSecurityApi.exportOverdueCsv(month, entityId);
      triggerSocialCsvDownload(res.filename, res.content_csv);
      message.success(`已导出 ${res.row_count} 条公司承担离职逾期费用台账（审计 #${res.audit_log_id}）`);
    } catch (err) {
      message.error(getErrMsg(err, '导出离职逾期台账失败'));
    } finally {
      setActionBusy(false);
    }
  };

  const headerControls = (
    <Space wrap>
      <Tag color="blue">仅限五险 · 不含公积金</Tag>
      {!canManage && overview && <Tag>只读模式</Tag>}
      <DatePicker
        picker="month"
        format="YYYY-MM"
        allowClear={false}
        aria-label="归属月份"
        value={dayjs(month, 'YYYY-MM')}
        onChange={val => {
          if (!val) return;
          setMonth(val.format('YYYY-MM'));
          resetImportPreview();
        }}
        style={{ width: 130 }}
      />
      <Select
        allowClear
        placeholder="全部参保主体"
        style={{ width: 200 }}
        value={entityId}
        onChange={val => setEntityId(val)}
        options={entities.map(e => ({
          value: e.id,
          label: e.is_enabled ? e.name : `${e.name}（已停用）`,
        }))}
      />
      <Button icon={<ReloadOutlined />} loading={overviewLoading} onClick={refreshAll}>
        刷新
      </Button>
    </Space>
  );

  return (
    <>
      <ScrollableListPage
        title="社保五险管理"
        activeKey={activeTab}
        onTabChange={handleTabChange}
        tabs={[
          {
            key: 'profiles',
            label: `五险参保档案（${overview?.total_profiles ?? 0}）`,
          },
          {
            key: 'tasks',
            label: (
              <Badge
                count={
                  (overview?.first_half_pending_count ?? 0) +
                  (overview?.second_half_pending_count ?? 0) +
                  (overview?.remove_pending_count ?? 0)
                }
                offset={[-2, 2]}
                size="small"
              >
                <span style={{ paddingRight: 18 }}>两轮增减员与回执</span>
              </Badge>
            ),
          },
          {
            key: 'payments',
            label: (
              <Badge count={overview?.open_alert_count ?? 0} offset={[-2, 2]} size="small">
                <span style={{ paddingRight: 18 }}>实缴导入与对账台账</span>
              </Badge>
            ),
          },
        ]}
        actions={headerControls}
        summary={
          <Space wrap align="center" size={8}>
            <SafetyOutlined style={{ fontSize: 16, color: '#1677ff' }} />
            <Typography.Text strong>社保五险管理</Typography.Text>
            <Typography.Text type="secondary">
              五险独立管理（养老、基本医疗、大额医疗互助、失业、工伤），严禁混入公积金
            </Typography.Text>
          </Space>
        }
        filters={
          <Row gutter={[12, 12]}>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic
                  title="在保人数"
                  value={overview?.insured_count ?? 0}
                  suffix={`/ ${overview?.total_profiles ?? 0}`}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic
                  title="当月待办增减员"
                  value={
                    (overview?.first_half_pending_count ?? 0) +
                    (overview?.second_half_pending_count ?? 0) +
                    (overview?.remove_pending_count ?? 0)
                  }
                  suffix="条"
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic
                  title="停保提醒日未停保"
                  value={overview?.stop_reminder_due_count ?? 0}
                  suffix="人"
                  styles={{
                    content: {
                      color: (overview?.stop_reminder_due_count ?? 0) > 0 ? '#cf1322' : undefined,
                    },
                  }}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic
                  title="个人五险合计"
                  prefix="¥"
                  precision={2}
                  value={overview?.personal_total ?? '0.00'}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic
                  title="公司承担五险合计"
                  prefix="¥"
                  precision={2}
                  value={overview?.company_total ?? '0.00'}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic
                  title="未处理对账预警"
                  value={overview?.open_alert_count ?? 0}
                  suffix="条"
                  styles={{
                    content: {
                      color: (overview?.open_alert_count ?? 0) > 0 ? '#d46b08' : '#389e0d',
                    },
                  }}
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
            {overviewError && (
              <Alert type="error" showIcon title="加载五险总览失败" description={overviewError} />
            )}

            {overview && !overview.calendar_ready && (
              <Alert
                type="warning"
                showIcon
                title="当月企业工作日历未补齐，无法自动计算倒数第 3 个工作日停保提醒日"
                description={overview.calendar_error}
              />
            )}

            {activeTab === 'profiles' && (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                  width: '100%',
                  minWidth: 0,
                }}
              >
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
                    <Input.Search
                      allowClear
                      placeholder="搜索员工姓名 / 工号 / 经办机构"
                      style={{ width: 280 }}
                      value={profileSearch}
                      onChange={e => setProfileSearch(e.target.value)}
                      onSearch={val => setDebouncedProfileSearch(val)}
                    />
                    <Input
                      allowClear
                      placeholder="参保城市（如 重庆 / 成都）"
                      style={{ width: 170 }}
                      value={profileCityFilter}
                      onChange={e => setProfileCityFilter(e.target.value)}
                    />
                    <Select
                      allowClear
                      placeholder="参保状态"
                      style={{ width: 170 }}
                      value={profileStatusFilter}
                      onChange={val => setProfileStatusFilter(val)}
                      options={PROFILE_STATUS_OPTIONS}
                    />
                  </Space>
                  {canManage && (
                    <Button
                      type="primary"
                      icon={<PlusOutlined />}
                      onClick={openCreateProfileModal}
                    >
                      新建五险档案
                    </Button>
                  )}
                </div>

                <Table
                  size="small"
                  rowKey="id"
                  loading={profilesLoading}
                  dataSource={profilesData?.items ?? []}
                  scroll={{ x: 1720 }}
                  pagination={{ pageSize: 20, showSizeChanger: false }}
                    columns={[
                      {
                        title: '工号',
                        dataIndex: 'employee_no',
                        width: 164,
                        onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                        onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                      },
                      {
                        title: '姓名',
                        dataIndex: 'person_name',
                        width: 210,
                        onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                        onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                        render: (name: string, row) => (
                          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, whiteSpace: 'nowrap' }}>
                            <span>{name}</span>
                            {row.manual_enrolled && (
                              <Tag color="purple" style={{ marginInlineEnd: 0 }}>
                                手动纳管
                              </Tag>
                            )}
                          </div>
                        ),
                      },
                      { title: '参保主体', dataIndex: 'payroll_entity_name', width: 144, ellipsis: true },
                      { title: '城市', dataIndex: 'city', width: 76 },
                      { title: '经办机构', dataIndex: 'agency', width: 112, ellipsis: true, render: v => v || '—' },
                      {
                        title: '参保状态',
                        dataIndex: 'status',
                        width: 108,
                        render: (st: string, row) => (
                          <Tag color={PROFILE_STATUS_COLORS[st] || 'default'}>
                            {row.status_label}
                          </Tag>
                        ),
                      },
                      {
                        title: '参保起始月',
                        dataIndex: 'start_month',
                        width: 102,
                        onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                        render: v => v || '—',
                      },
                      {
                        title: '停保月',
                        dataIndex: 'stop_month',
                        width: 92,
                        onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                        onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                        render: v => v || '—',
                      },
                      {
                        title: '五险缴费基数',
                        dataIndex: 'contribution_base',
                        width: 120,
                        align: 'right',
                        render: formatPayrollYuan,
                      },
                      {
                        title: '身份证号（脱敏）',
                        dataIndex: 'id_number_masked',
                        width: 215,
                        render: (v: string, row: SocialSecurityProfileOut) => (
                          <Space size={4} wrap>
                            <span>{v || '未登记'}</span>
                            {canExportSensitive && v && (
                              <Button
                                type="link"
                                size="small"
                                style={{ paddingInline: 0 }}
                                onClick={() => {
                                  revealSeqRef.current += 1;
                                  revealCtrlRef.current?.abort();
                                  revealCtrlRef.current = null;
                                  setRevealBusy(false);
                                  setRevealTarget(row);
                                  setRevealReason('');
                                  setRevealError(null);
                                  setRevealedId(null);
                                }}
                              >
                                查看完整号
                              </Button>
                            )}
                          </Space>
                        ),
                      },
                      {
                        title: '暂缓/代缴说明',
                        dataIndex: 'defer_or_proxy_note',
                        width: 180,
                        render: (v: string) => (v ? <ClampedCellText text={v} /> : '—'),
                      },
                      {
                        title: '操作',
                        key: 'actions',
                        fixed: 'right',
                        width: 150,
                        render: (_, row) => (
                          <Space size={4}>
                            <Button
                              type="link"
                              size="small"
                              icon={<HistoryOutlined />}
                              onClick={() => setHistoryDrawerProfile(row)}
                            >
                              调基历史
                            </Button>
                            {canManage && (
                              <Button
                                type="link"
                                size="small"
                                onClick={() => openEditProfileModal(row)}
                              >
                                编辑
                              </Button>
                            )}
                          </Space>
                        ),
                      },
                    ]}
                  />
              </div>
            )}

            {activeTab === 'tasks' && (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                  width: '100%',
                  minWidth: 0,
                }}
              >
                {stopReminderData && (
                  <Alert
                    type={stopReminderData.pending_count > 0 ? 'warning' : 'success'}
                    showIcon
                    title={`${stopReminderData.month} 离职停保提醒节点（倒数第 3 个工作日）：${stopReminderData.third_last_working_day}`}
                    description={
                      stopReminderData.pending_count > 0
                        ? `当前共有 ${stopReminderData.pending_count} 名当月离职员工尚未完成停保回执确认，请尽快办理防止产生公司承担的逾期费用。`
                        : '当月全部离职员工均已完成停保回执确认。'
                    }
                    action={
                      <Space wrap>
                        {stopReminderData.pending_count > 0 && (
                          <Button
                            size="small"
                            onClick={() => setStopReminderModalOpen(true)}
                          >
                            查看未停保名单
                          </Button>
                        )}
                        {canManage && stopReminderData.pending_count > 0 && (
                          <Button
                            size="small"
                            type="primary"
                            icon={<BellOutlined />}
                            loading={actionBusy}
                            onClick={() => void handlePushStopReminders()}
                          >
                            推送停保预警
                          </Button>
                        )}
                      </Space>
                    }
                  />
                )}

                <Alert
                  type="info"
                  showIcon
                  title="回执驱动参保状态红线：15日前入职走当月上半月批次，15日后入职走下半月（可一键合并至次月上半月）；必须上传受控回执凭证确认办结后，员工档案才转为「在保」或「已停保」。"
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
                      placeholder="按批次筛选"
                      style={{ width: 210 }}
                      value={taskRoundFilter}
                      onChange={val => setTaskRoundFilter(val)}
                      options={[
                        { value: 'FIRST_HALF', label: '上半月批次（当月15~20日）' },
                        { value: 'SECOND_HALF_NEXT_MONTH', label: '下半月批次（次月月初）' },
                        { value: 'MERGED_NEXT_FIRST_HALF', label: '已合并至次月上半月' },
                        { value: 'MONTHLY_REMOVE', label: '当月减员批次' },
                      ]}
                    />
                    <Select
                      allowClear
                      placeholder="按办理状态筛选"
                      style={{ width: 150 }}
                      value={taskStatusFilter}
                      onChange={val => setTaskStatusFilter(val)}
                      options={[
                        { value: 'PENDING', label: '待办理' },
                        { value: 'SUBMITTED', label: '已提交' },
                        { value: 'SUCCEEDED', label: '办理成功' },
                        { value: 'FAILED', label: '办理失败' },
                      ]}
                    />
                  </Space>

                  <Space wrap>
                    {canManage && (
                      <>
                        <Button
                          type="primary"
                          icon={<SyncOutlined />}
                          loading={actionBusy}
                          onClick={() => void handleSyncTasks()}
                        >
                          同步本月待办
                        </Button>
                        <Button
                          icon={<SendOutlined />}
                          loading={actionBusy}
                          onClick={() => void handleMergeNextMonth()}
                        >
                          下半月合并至次月
                        </Button>
                      </>
                    )}
                    <Button
                      icon={<DownloadOutlined />}
                      loading={actionBusy}
                      onClick={() => void handleExportTasks(false)}
                    >
                      导出申报 CSV（脱敏）
                    </Button>
                    {canExportSensitive && (
                      <Button
                        danger
                        icon={<DownloadOutlined />}
                        loading={actionBusy}
                        onClick={() => {
                          setPlaintextExportReason('');
                          setPlaintextExportOpen(true);
                        }}
                      >
                        导出申报 CSV（明文证件）
                      </Button>
                    )}
                  </Space>
                </div>

                <Table
                  size="small"
                  rowKey="id"
                  loading={tasksLoading}
                  dataSource={tasksData?.items ?? []}
                  scroll={{ x: 'max-content' }}
                  pagination={{ pageSize: 20, showSizeChanger: false }}
                    columns={[
                      {
                        title: '批次',
                        dataIndex: 'batch_round_label',
                        width: 225,
                      },
                      {
                        title: '类型',
                        dataIndex: 'task_type_label',
                        width: 90,
                        render: (label: string, row) => (
                          <Tag color={row.task_type === 'REMOVE' ? 'volcano' : 'blue'}>
                            {label}
                          </Tag>
                        ),
                      },
                      { title: '工号', dataIndex: 'employee_no', width: 155 },
                      { title: '姓名', dataIndex: 'person_name', width: 145 },
                      { title: '参保主体', dataIndex: 'payroll_entity_name', width: 150 },
                      {
                        title: '状态',
                        dataIndex: 'status',
                        width: 95,
                        render: (st: string, row) => (
                          <Tag color={TASK_STATUS_COLORS[st] || 'default'}>
                            {row.status_label}
                          </Tag>
                        ),
                      },
                      { title: '生效月', dataIndex: 'effective_month', width: 85, render: v => v || '—' },
                      { title: '触发来源', dataIndex: 'trigger_source_label', width: 155 },
                      { title: '触发日期', dataIndex: 'trigger_date', width: 105, render: v => v || '—' },
                      {
                        title: '回执凭证',
                        key: 'receipt',
                        width: 165,
                        render: (_, row) =>
                          row.receipt_file_id ? (
                            <a
                              href={row.receipt_download_url}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              <FileTextOutlined /> {row.receipt_file_name || '下载回执'}
                            </a>
                          ) : (
                            <Typography.Text type="secondary">未上传</Typography.Text>
                          ),
                      },
                      {
                        title: '失败原因 / 备注',
                        key: 'note',
                        width: 190,
                        render: (_, row) => {
                          const text = row.failure_reason || row.note;
                          return text ? <ClampedCellText text={text} /> : '—';
                        },
                      },
                      {
                        title: '操作',
                        key: 'actions',
                        fixed: 'right',
                        width: 220,
                        render: (_, row) => {
                          if (row.batch_round === 'MERGED_NEXT_FIRST_HALF') {
                            return <Tag>已合并至次月</Tag>;
                          }
                          if (row.status === 'SUCCEEDED') {
                            return <Tag color="green">已回执办结锁定</Tag>;
                          }
                          if (!canManage) {
                            return <Typography.Text type="secondary">仅查看</Typography.Text>;
                          }
                          return (
                            <Space size={4} wrap>
                              {(row.status === 'PENDING' || row.status === 'FAILED') && (
                                <Button
                                  size="small"
                                  onClick={() => void handleSubmitTask(row)}
                                  loading={actionBusy}
                                >
                                  标记已提交
                                </Button>
                              )}
                              {row.status === 'SUBMITTED' && (
                                <>
                                  <Button
                                    size="small"
                                    type="primary"
                                    icon={<UploadOutlined />}
                                    onClick={() => openCompleteModal(row)}
                                  >
                                    回执办结
                                  </Button>
                                  <Button
                                    size="small"
                                    danger
                                    icon={<CloseCircleOutlined />}
                                    onClick={() => openFailModal(row)}
                                  >
                                    失败
                                  </Button>
                                </>
                              )}
                            </Space>
                          );
                        },
                      },
                    ]}
                  />
              </div>
            )}

            {activeTab === 'payments' && (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 16,
                  width: '100%',
                  minWidth: 0,
                }}
              >
                {/* 混合多文件批量导入卡片 */}
                {canManage && (
                  <Card
                    size="small"
                    title="重庆 16+10 列（.xls/.xlsx）与成都 7 列（.xlsx/.xls）多文件批量导入"
                    extra={
                      <Space wrap>
                        <Button
                          loading={importBusy}
                          onClick={() => void runPreviewImport(fileOverrides)}
                        >
                          校验并预览
                        </Button>
                        <Button
                          type="primary"
                          disabled={importBusy || !importPreview?.can_confirm || previewDirty}
                          loading={importBusy}
                          onClick={() => void handleConfirmImport()}
                        >
                          确认导入并智能对账
                        </Button>
                      </Space>
                    }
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
                      <Space wrap>
                        <Select
                          placeholder="选择导入归属主体"
                          style={{ width: 220 }}
                          value={importEntityId}
                          onChange={val => {
                            setImportEntityId(val);
                            resetImportPreview();
                          }}
                          options={entities.map(e => ({
                            value: e.id,
                            label: e.is_enabled ? e.name : `${e.name}（已停用）`,
                          }))}
                        />
                        <Input
                          placeholder="批次备注（选填）"
                          style={{ width: 280 }}
                          value={importNote}
                          onChange={e => setImportNote(e.target.value)}
                        />
                        <Typography.Text type="secondary">
                          默认归属月：{month}（跨月补缴按所属期自动归集并标注）
                        </Typography.Text>
                      </Space>

                      <Upload.Dragger
                        multiple
                        accept=".xls,.xlsx"
                        fileList={importFiles}
                        beforeUpload={() => false}
                        onChange={info => {
                          setImportFiles(info.fileList);
                          resetImportPreview();
                        }}
                        onRemove={file => {
                          resetImportPreview();
                          setFileOverrides(prev => {
                            const next = { ...prev };
                            delete next[file.name];
                            return next;
                          });
                        }}
                      >
                        <p className="ant-upload-drag-icon">
                          <InboxOutlined />
                        </p>
                        <p className="ant-upload-text">
                          点击或拖拽上传多个 .xls / .xlsx 文件（可一次混合上传重庆申报表、税票表及成都单险种表）
                        </p>
                        <p className="ant-upload-hint">
                          系统自动识别模板、按全文本读取证件号防科学计数法、自动去重，并禁止导入公积金文件。
                        </p>
                      </Upload.Dragger>

                      {importError && (
                        <Alert type="error" showIcon title={importError} />
                      )}

                      {importPreview && (
                        <div
                          style={{
                            display: 'flex',
                            flexDirection: 'column',
                            gap: 8,
                            width: '100%',
                            minWidth: 0,
                          }}
                        >
                          {previewDirty && (
                            <Alert
                              type="warning"
                              showIcon
                              title="成都文件标签已修改，请重新点击「校验并预览」后再确认导入"
                            />
                          )}
                          <Alert
                            type={importPreview.can_confirm && !previewDirty ? 'success' : 'warning'}
                            showIcon
                            title={`预检汇总（${importPreview.payroll_entity_name} · ${importPreview.default_month}）：共 ${importPreview.file_count} 个文件，新增明细 ${importPreview.new_detail_rows} 条，跳过重复 ${importPreview.skipped_duplicate_rows} 条，补缴 ${importPreview.backpay_row_count} 条，税票 ${importPreview.tax_receipt_count} 条`}
                            description={`本次新增个人扣款合计 ${formatPayrollYuan(importPreview.personal_total)}，公司承担合计 ${formatPayrollYuan(importPreview.company_total)}，税票汇总 ${formatPayrollYuan(importPreview.tax_receipt_total)}。`}
                          />

                          <Table
                            size="small"
                            rowKey="filename"
                            pagination={false}
                            scroll={{ x: 'max-content' }}
                            dataSource={importPreview.files}
                              columns={[
                                { title: '文件名', dataIndex: 'filename', width: 220 },
                                { title: '识别模板', dataIndex: 'template_label', width: 190 },
                                {
                                  title: '成都标签确认 / 覆盖',
                                  key: 'cd_override',
                                  width: 310,
                                  render: (_, f) =>
                                    f.template_type === 'CD_7' ? (
                                      <Space size={4} wrap>
                                        <Input
                                          size="small"
                                          style={{ width: 92 }}
                                          placeholder="YYYY-MM"
                                          value={
                                            fileOverrides[f.filename]?.fee_month ??
                                            f.detected_month ??
                                            month
                                          }
                                          onChange={e =>
                                            updateFileOverride(f.filename, {
                                              fee_month: e.target.value.trim(),
                                            })
                                          }
                                        />
                                        <Select
                                          size="small"
                                          style={{ width: 115 }}
                                          placeholder="险种"
                                          value={
                                            fileOverrides[f.filename]?.insurance_type ??
                                            f.detected_insurance_type ??
                                            undefined
                                          }
                                          options={INSURANCE_OPTIONS}
                                          onChange={val =>
                                            updateFileOverride(f.filename, { insurance_type: val })
                                          }
                                        />
                                        <Select
                                          size="small"
                                          style={{ width: 92 }}
                                          placeholder="缴纳方"
                                          value={
                                            fileOverrides[f.filename]?.payer_side ??
                                            f.detected_payer_side ??
                                            undefined
                                          }
                                          options={PAYER_SIDE_OPTIONS}
                                          onChange={val =>
                                            updateFileOverride(f.filename, { payer_side: val })
                                          }
                                        />
                                      </Space>
                                    ) : (
                                      <Typography.Text type="secondary">自动解析</Typography.Text>
                                    ),
                                },
                                { title: '新增', dataIndex: 'valid_count', width: 65, align: 'right' },
                                { title: '重复跳过', dataIndex: 'duplicate_count', width: 80, align: 'right' },
                                { title: '税票', dataIndex: 'tax_receipt_count', width: 65, align: 'right' },
                                {
                                  title: '异常',
                                  dataIndex: 'error_count',
                                  width: 65,
                                  align: 'right',
                                  render: (n: number) =>
                                    n > 0 ? <Tag color="red">{n}</Tag> : <Tag color="green">0</Tag>,
                                },
                              ]}
                            />

                            {importPreview.errors.length > 0 && (
                              <Alert
                                type="error"
                                showIcon
                                title={`共 ${importPreview.errors.length} 处预检错误`}
                                description={
                                  <ul style={{ margin: 0, paddingLeft: 18 }}>
                                    {importPreview.errors.slice(0, 8).map((e, idx) => (
                                      <li key={`${e.filename}-${e.row_no}-${idx}`}>
                                        {e.filename}（第 {e.row_no} 行）：{e.message}
                                      </li>
                                    ))}
                                  </ul>
                                }
                              />
                            )}
                          </div>
                        )}
                      </div>
                    </Card>
                  )}

                  {/* 税票总额交叉核验条 */}
                  {ledgerData && (
                    <Alert
                      type={
                        ledgerData.tax_receipt_count > 0 &&
                        Number(ledgerData.tax_receipt_diff) !== 0
                          ? 'warning'
                          : 'info'
                      }
                      showIcon
                      title={`费款所属月 ${ledgerData.fee_month} 总额交叉核验：按人明细合计 ${formatPayrollYuan(ledgerData.detail_grand_total)}（个人 ${formatPayrollYuan(ledgerData.personal_total)} + 公司 ${formatPayrollYuan(ledgerData.company_total)}）｜ 重庆税票汇总 ${formatPayrollYuan(ledgerData.tax_receipt_total)}（${ledgerData.tax_receipt_count} 张）｜ 差额 ${formatPayrollYuan(ledgerData.tax_receipt_diff)}`}
                      description="注：重庆 10 列税票表仅作主体级总额交叉核验，绝不重复计入按人五险扣款。"
                    />
                  )}

                  {/* 子视图切换与操作按钮 */}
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
                    <Segmented
                      value={paymentSubTab}
                      onChange={v => setPaymentSubTab(v as PaymentSubTab)}
                      options={[
                        {
                          value: 'summaries',
                          label: `员工月度实缴汇总 (${ledgerData?.summary_count ?? 0})`,
                        },
                        {
                          value: 'alerts',
                          label: `5类智能对账预警 (${ledgerData?.open_alert_count ?? 0})`,
                        },
                        {
                          value: 'overdue',
                          label: `公司承担离职逾期费用 (${ledgerData?.overdue_expense_count ?? 0})`,
                        },
                        {
                          value: 'tax_receipts',
                          label: `税票汇总核验 (${ledgerData?.tax_receipt_count ?? 0})`,
                        },
                      ]}
                    />

                    <Space wrap>
                      {canManage && (
                        <Button
                          icon={<SyncOutlined />}
                          loading={actionBusy}
                          onClick={() => void handleReconcile()}
                        >
                          重跑智能对账
                        </Button>
                      )}
                      {paymentSubTab === 'summaries' && (
                        <Button
                          icon={<DownloadOutlined />}
                          loading={actionBusy}
                          onClick={() => void handleExportLedger()}
                        >
                          导出月度台账 CSV
                        </Button>
                      )}
                      {paymentSubTab === 'alerts' && canManage && (
                        <Button
                          icon={<BellOutlined />}
                          loading={actionBusy}
                          disabled={(ledgerData?.open_alert_count ?? 0) === 0}
                          onClick={() => void handlePushAlerts()}
                        >
                          推送异常预警
                        </Button>
                      )}
                      {paymentSubTab === 'overdue' && (
                        <Button
                          icon={<DownloadOutlined />}
                          loading={actionBusy}
                          onClick={() => void handleExportOverdue()}
                        >
                          导出离职逾期费用 CSV
                        </Button>
                      )}
                    </Space>
                  </div>

                  {/* Sub-tab 1: 按人五险权威月度台账 */}
                  {paymentSubTab === 'summaries' && (
                    <Table
                      size="small"
                      rowKey="id"
                      loading={ledgerLoading}
                      dataSource={ledgerData?.summaries ?? []}
                      scroll={{ x: 'max-content' }}
                      pagination={{ pageSize: 20, showSizeChanger: false }}
                      columns={[
                        { title: '主体', dataIndex: 'payroll_entity_name', width: 150, ellipsis: true },
                        {
                          title: '工号',
                          dataIndex: 'employee_no',
                          width: 160,
                          onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                          render: v => v || '未匹配',
                        },
                        {
                          title: '姓名',
                          dataIndex: 'person_name',
                          width: 120,
                          onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                        },
                        {
                          title: '证件号（脱敏）',
                          dataIndex: 'id_number_masked',
                          width: 188,
                          onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                        },
                        {
                          title: '个人养老',
                          dataIndex: 'personal_pension',
                          width: 105,
                          align: 'right',
                          render: formatPayrollYuan,
                        },
                        {
                          title: '个人医疗(含大额)',
                          dataIndex: 'personal_medical',
                          width: 130,
                          align: 'right',
                          render: formatPayrollYuan,
                        },
                        {
                          title: '个人失业',
                          dataIndex: 'personal_unemployment',
                          width: 100,
                          align: 'right',
                          render: formatPayrollYuan,
                        },
                        {
                          title: '个人合计',
                          dataIndex: 'personal_total',
                          width: 110,
                          align: 'right',
                          render: v => <strong>{formatPayrollYuan(v)}</strong>,
                        },
                        {
                          title: '公司承担合计',
                          dataIndex: 'company_total',
                          width: 120,
                          align: 'right',
                          render: formatPayrollYuan,
                        },
                        {
                          title: '标记与对账状态',
                          key: 'status',
                          width: 156,
                          onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                          render: (_, row) => (
                            <Space size={4} wrap>
                              <Tag
                                style={{ marginInlineEnd: 0 }}
                                color={
                                  row.reconciliation_status === 'ALERT'
                                    ? 'red'
                                    : row.reconciliation_status === 'RESOLVED'
                                      ? 'blue'
                                      : 'green'
                                }
                              >
                                {row.reconciliation_status_label}
                              </Tag>
                              {row.has_backpay && (
                                <Tag color="orange" style={{ marginInlineEnd: 0 }}>
                                  含跨月补缴
                                </Tag>
                              )}
                              {row.is_company_borne_overdue && (
                                <Tag color="purple" style={{ marginInlineEnd: 0 }}>
                                  离职逾期公司承担
                                </Tag>
                              )}
                            </Space>
                          ),
                        },
                      ]}
                    />
                  )}

                  {/* Sub-tab 2: 5类智能对账预警 */}
                  {paymentSubTab === 'alerts' && (
                    <div
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 10,
                        width: '100%',
                        minWidth: 0,
                      }}
                    >
                      <Space wrap>
                        <Tag.CheckableTag
                          checked={!alertKindFilter}
                          onChange={() => setAlertKindFilter(undefined)}
                        >
                          全部预警（{ledgerData?.open_alert_count ?? 0} 未处理）
                        </Tag.CheckableTag>
                        {Object.entries(ALERT_KIND_LABELS).map(([code, label]) => (
                          <Tag.CheckableTag
                            key={code}
                            checked={alertKindFilter === code}
                            onChange={checked => setAlertKindFilter(checked ? code : undefined)}
                          >
                            {label}（{ledgerData?.alert_counts_by_kind?.[code] ?? 0}）
                          </Tag.CheckableTag>
                        ))}
                      </Space>
                      <Table
                        size="small"
                        rowKey="id"
                        loading={ledgerLoading}
                        dataSource={ledgerData?.alerts ?? []}
                        scroll={{ x: 'max-content' }}
                        pagination={{ pageSize: 20, showSizeChanger: false }}
                        columns={[
                          {
                            title: '预警类型',
                            dataIndex: 'alert_kind_label',
                            width: 155,
                            render: (label: string, row) => (
                              <Tag color={row.is_resolved ? 'default' : 'red'}>{label}</Tag>
                            ),
                          },
                          { title: '主体', dataIndex: 'payroll_entity_name', width: 145 },
                          { title: '工号', dataIndex: 'employee_no', width: 145, render: v => v || '—' },
                          { title: '姓名', dataIndex: 'person_name', width: 140, render: v => v || '—' },
                          {
                            title: '预警说明',
                            dataIndex: 'summary',
                            render: (v: string) => <ClampedCellText text={v} />,
                          },
                          {
                            title: '状态',
                            key: 'resolved',
                            width: 110,
                            render: (_, row) =>
                              row.is_resolved ? (
                                <Tag color="green" icon={<CheckCircleOutlined />}>
                                  已核验关闭
                                </Tag>
                              ) : (
                                <Tag color="orange">待核验</Tag>
                              ),
                          },
                          {
                            title: '处理说明 / 操作',
                            key: 'action',
                            fixed: 'right',
                            width: 180,
                            render: (_, row) =>
                              row.is_resolved ? (
                                <ClampedCellText
                                  text={`${row.resolve_note}${row.resolved_by_name ? `（${row.resolved_by_name}）` : ''}`}
                                />
                              ) : canManage ? (
                                <Button
                                  size="small"
                                  type="link"
                                  onClick={() => {
                                    setResolveAlertTarget(row);
                                    setResolveAlertNote('');
                                    setResolveAlertError(null);
                                  }}
                                >
                                  核验关闭
                                </Button>
                              ) : (
                                '—'
                              ),
                          },
                        ]}
                      />
                    </div>
                  )}

                  {/* Sub-tab 3: 公司承担离职逾期社保费用台账 */}
                  {paymentSubTab === 'overdue' && (
                    <div
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 10,
                        width: '100%',
                        minWidth: 0,
                      }}
                    >
                      <Alert
                        type="warning"
                        showIcon
                        title={`离职逾期社保费用合计 ${formatPayrollYuan(ledgerData?.overdue_expense_total ?? '0.00')}（${ledgerData?.overdue_expense_count ?? 0} 人）`}
                        description="员工已于费款所属月前离职且无下月薪资可扣，逾期未停保产生的个人与单位五险费用依法全部由公司承担，严禁向离职员工追缴或流向负实发算薪。"
                      />
                      <Table
                        size="small"
                        rowKey="id"
                        loading={ledgerLoading}
                        dataSource={ledgerData?.overdue_expenses ?? []}
                        scroll={{ x: 'max-content' }}
                        pagination={{ pageSize: 20, showSizeChanger: false }}
                        columns={[
                          { title: '参保主体', dataIndex: 'payroll_entity_name', width: 150 },
                          {
                            title: '来源类型',
                            dataIndex: 'source_type_label',
                            width: 130,
                            render: (label: string, row) => (
                              <Tag color={row.source_type === 'PAYROLL_NEGATIVE_GUARD' ? 'purple' : 'orange'}>
                                {label || '对账识别'}
                              </Tag>
                            ),
                          },
                          { title: '工号', dataIndex: 'employee_no', width: 145 },
                          { title: '姓名', dataIndex: 'person_name', width: 140 },
                          {
                            title: '离职最后工作日',
                            dataIndex: 'resignation_last_working_date',
                            width: 130,
                            render: v => v || '未登记',
                          },
                          {
                            title: '个人部分转公司承担',
                            dataIndex: 'personal_amount',
                            width: 145,
                            align: 'right',
                            render: formatPayrollYuan,
                          },
                          {
                            title: '单位部分',
                            dataIndex: 'company_amount',
                            width: 115,
                            align: 'right',
                            render: formatPayrollYuan,
                          },
                          {
                            title: '公司承担总费用',
                            dataIndex: 'total_amount',
                            width: 130,
                            align: 'right',
                            render: v => <strong>{formatPayrollYuan(v)}</strong>,
                          },
                          {
                            title: '说明',
                            dataIndex: 'reason_note',
                            render: (v: string) => <ClampedCellText text={v} />,
                          },
                        ]}
                      />
                    </div>
                  )}

                  {/* Sub-tab 4: 重庆10列税票汇总核验 */}
                  {paymentSubTab === 'tax_receipts' && (
                    <Table
                      size="small"
                      rowKey="id"
                      loading={ledgerLoading}
                      dataSource={ledgerData?.tax_receipts ?? []}
                      scroll={{ x: 'max-content' }}
                      pagination={{ pageSize: 20, showSizeChanger: false }}
                      columns={[
                        { title: '参保主体', dataIndex: 'payroll_entity_name', width: 150 },
                        { title: '电子税票号码', dataIndex: 'tax_receipt_no', width: 170 },
                        { title: '征收项目', dataIndex: 'levy_project', width: 140 },
                        { title: '征收品目', dataIndex: 'levy_item', width: 160 },
                        {
                          title: '实缴金额',
                          dataIndex: 'paid_amount',
                          width: 120,
                          align: 'right',
                          render: v => <strong>{formatPayrollYuan(v)}</strong>,
                        },
                        {
                          title: '费款所属期',
                          key: 'period',
                          width: 190,
                          render: (_, r) => `${r.period_start} ~ ${r.period_end}`,
                        },
                        { title: '经办机构', dataIndex: 'agency', width: 140, render: v => v || '—' },
                        { title: '来源文件', dataIndex: 'source_filename', width: 180 },
                      ]}
                    />
                  )}
              </div>
            )}
          </div>
        </div>
      </ScrollableListPage>

      {/* 新建 / 编辑五险参保档案弹窗 */}
      <Modal
        open={profileModalOpen}
        title={editingProfile ? `编辑五险档案：${editingProfile.person_name}` : '新建五险参保档案'}
        onCancel={() => setProfileModalOpen(false)}
        onOk={() => void handleSaveProfile()}
        confirmLoading={profileSaving}
        width={680}
        destroyOnHidden
      >
        <Form form={profileForm} layout="vertical">
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item
                name="person_id"
                label="选择员工"
                rules={[{ required: true, message: '请选择员工' }]}
              >
                <Select
                  showSearch
                  disabled={Boolean(editingProfile)}
                  filterOption={false}
                  loading={personSearchLoading}
                  placeholder="输入姓名或工号检索"
                  onSearch={kw => schedulePersonSearch(kw)}
                  onChange={val => {
                    const hit = mergedPersonOptions.find(p => p.person_id === val) ?? null;
                    setSelectedPersonOption(hit);
                    if (hit?.default_entity_id && !editingProfile) {
                      profileForm.setFieldValue('payroll_entity_id', hit.default_entity_id);
                    }
                  }}
                  options={mergedPersonOptions.map(p => ({
                    value: p.person_id,
                    label: `${p.person_name}（${p.employee_no || `ID:${p.person_id}`}）`,
                  }))}
                />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item
                name="payroll_entity_id"
                label="参保主体"
                rules={[{ required: true, message: '请选择参保主体' }]}
              >
                <Select
                  placeholder="选择发薪/参保主体"
                  options={entities
                    .filter(e => e.is_enabled || e.id === editingProfile?.payroll_entity_id)
                    .map(e => ({
                      value: e.id,
                      label: e.is_enabled ? e.name : `${e.name}（已停用）`,
                    }))}
                />
              </Form.Item>
            </Col>
          </Row>

          <Row gutter={12}>
            <Col span={8}>
              <Form.Item
                name="city"
                label="参保城市"
                rules={[{ required: true, whitespace: true, message: '请填写参保城市' }]}
              >
                <Input placeholder="如 重庆 / 成都" />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="agency" label="参保经办机构">
                <Input placeholder="如 重庆两江新区社保局" />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="status" label="参保状态">
                <Select options={PROFILE_STATUS_OPTIONS} />
              </Form.Item>
            </Col>
          </Row>

          <Row gutter={12}>
            <Col span={8}>
              <Form.Item
                name="contribution_base"
                label="五险缴费基数（元）"
                rules={[{ required: true, message: '请输入五险缴费基数' }]}
              >
                <InputNumber min={0} precision={2} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item
                name="start_month"
                label="参保起始月"
                rules={[{ pattern: MONTH_FORMAT_REGEX, message: '格式须为 YYYY-MM' }]}
              >
                <Input placeholder="YYYY-MM（选填）" />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item
                name="stop_month"
                label="停保月份"
                rules={[{ pattern: MONTH_FORMAT_REGEX, message: '格式须为 YYYY-MM' }]}
              >
                <Input placeholder="YYYY-MM（选填）" />
              </Form.Item>
            </Col>
          </Row>

          <Row gutter={12}>
            <Col span={8}>
              <Form.Item
                name="base_effective_month"
                label="本次调基生效月"
                rules={[{ pattern: MONTH_FORMAT_REGEX, message: '格式须为 YYYY-MM' }]}
              >
                <Input placeholder="YYYY-MM" />
              </Form.Item>
            </Col>
            <Col span={16}>
              <Form.Item name="base_change_reason" label="调基说明">
                <Input placeholder="缴费基数变更时记入调基历史" />
              </Form.Item>
            </Col>
          </Row>

          <Form.Item name="defer_or_proxy_note" label="暂缓参保 / 代缴说明">
            <Input.TextArea rows={2} maxLength={500} placeholder="如：试用期暂缓至次月补缴 / 成都地区由沐晨代缴" />
          </Form.Item>

          <Form.Item name="manual_enrolled" valuePropName="checked" style={{ marginBottom: 0 }}>
            <Checkbox>手动纳管五险（非全职人员需纳入五险时勾选）</Checkbox>
          </Form.Item>
        </Form>
      </Modal>

      {/* 调基历史抽屉 */}
      <Drawer
        open={Boolean(historyDrawerProfile)}
        title={`五险调基历史：${historyDrawerProfile?.person_name ?? ''}`}
        onClose={() => setHistoryDrawerProfile(null)}
        size="large"
      >
        {historyDrawerProfile && (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            <Descriptions
              bordered
              size="small"
              column={2}
              items={[
                { key: 'emp_no', label: '员工工号', children: historyDrawerProfile.employee_no || '—' },
                { key: 'entity', label: '参保主体', children: historyDrawerProfile.payroll_entity_name },
                { key: 'base', label: '当前基数', children: formatPayrollYuan(historyDrawerProfile.contribution_base) },
                { key: 'status', label: '参保状态', children: historyDrawerProfile.status_label },
              ]}
            />
            <Table
              size="small"
              rowKey="id"
              pagination={false}
              dataSource={historyDrawerProfile.base_histories}
              columns={[
                { title: '生效月', dataIndex: 'effective_month', width: 100 },
                {
                  title: '原基数',
                  dataIndex: 'previous_base',
                  width: 110,
                  align: 'right',
                  render: v => (v != null ? formatPayrollYuan(v) : '建档初始'),
                },
                {
                  title: '新基数',
                  dataIndex: 'new_base',
                  width: 110,
                  align: 'right',
                  render: v => <strong>{formatPayrollYuan(v)}</strong>,
                },
                { title: '调基原因', dataIndex: 'reason' },
                { title: '操作人', dataIndex: 'changed_by_name', width: 100 },
              ]}
            />
          </Space>
        )}
      </Drawer>

      {/* 上传回执确认办结弹窗 */}
      <Modal
        open={Boolean(completeTaskTarget)}
        title={`上传社保回执并确认办结：${completeTaskTarget?.person_name ?? ''}`}
        onCancel={() => setCompleteTaskTarget(null)}
        onOk={() => void handleCompleteTask()}
        confirmLoading={actionBusy}
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {completeError && <Alert type="error" showIcon title={completeError} />}
          <Alert
            type="info"
            showIcon
            title={
              completeTaskTarget?.task_type === 'REMOVE'
                ? '确认办结后，员工五险参保档案将自动更新为「已停保」并记录停保月。'
                : '确认办结后，员工五险参保档案将自动更新为「在保」并记录参保起始月。'
            }
          />
          <div>
            <Typography.Text strong>回执凭证（必传，PDF / PNG / JPG / WEBP）：</Typography.Text>
            <div style={{ marginTop: 6 }}>
              <Upload
                maxCount={1}
                accept=".pdf,.png,.jpg,.jpeg,.webp"
                fileList={receiptFileList}
                beforeUpload={() => false}
                onChange={info => {
                  setReceiptFileList(info.fileList.slice(-1));
                  setCompleteError(null);
                }}
                onRemove={() => {
                  setReceiptFileList([]);
                  setCompleteError(null);
                }}
              >
                <Button icon={<UploadOutlined />}>选择回执文件</Button>
              </Upload>
            </div>
          </div>
          <div>
            <Typography.Text strong>生效月份（YYYY-MM）：</Typography.Text>
            <Input
              style={{ marginTop: 4 }}
              value={completeEffMonth}
              onChange={e => setCompleteEffMonth(e.target.value)}
              placeholder="YYYY-MM"
            />
          </div>
          <div>
            <Typography.Text strong>办理备注（选填）：</Typography.Text>
            <Input.TextArea
              style={{ marginTop: 4 }}
              rows={2}
              value={completeNote}
              onChange={e => setCompleteNote(e.target.value)}
            />
          </div>
        </Space>
      </Modal>

      {/* 登记办理失败弹窗 */}
      <Modal
        open={Boolean(failTaskTarget)}
        title={`登记办理失败：${failTaskTarget?.person_name ?? ''}`}
        onCancel={() => setFailTaskTarget(null)}
        onOk={() => void handleFailTask()}
        confirmLoading={actionBusy}
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {failError && <Alert type="error" showIcon title={failError} />}
          <div>
            <Typography.Text strong>失败原因（必填）：</Typography.Text>
            <Input.TextArea
              style={{ marginTop: 4 }}
              rows={3}
              value={failReason}
              onChange={e => setFailReason(e.target.value)}
              placeholder="如：员工原单位尚未停保导致社保网报系统驳回"
            />
          </div>
          <div>
            <Typography.Text strong>补充备注（选填）：</Typography.Text>
            <Input
              style={{ marginTop: 4 }}
              value={failNote}
              onChange={e => setFailNote(e.target.value)}
            />
          </div>
        </Space>
      </Modal>

      {/* 离职未停保明细弹窗 */}
      <Modal
        open={stopReminderModalOpen}
        title={`${stopReminderData?.month ?? month} 当月离职尚未停保员工名单`}
        onCancel={() => setStopReminderModalOpen(false)}
        footer={null}
        width={760}
      >
        <Table
          size="small"
          rowKey="person_id"
          pagination={false}
          dataSource={stopReminderData?.items ?? []}
          columns={[
            { title: '工号', dataIndex: 'employee_no', width: 145 },
            { title: '姓名', dataIndex: 'person_name', width: 140 },
            { title: '参保主体', dataIndex: 'payroll_entity_name', width: 150 },
            { title: '离职最后工作日', dataIndex: 'last_working_date', width: 130 },
            { title: '当前参保状态', dataIndex: 'profile_status_label', width: 110 },
            { title: '减员任务状态', dataIndex: 'remove_task_status_label' },
          ]}
        />
      </Modal>

      {/* 预警核验关闭弹窗 */}
      <Modal
        open={Boolean(resolveAlertTarget)}
        title={`核验关闭预警：${resolveAlertTarget?.alert_kind_label ?? ''}`}
        onCancel={() => setResolveAlertTarget(null)}
        onOk={() => void handleResolveAlert()}
        confirmLoading={actionBusy}
        destroyOnHidden
      >
        <Space orientation="vertical" size={10} style={{ width: '100%' }}>
          {resolveAlertError && <Alert type="error" showIcon title={resolveAlertError} />}
          <Typography.Paragraph style={{ marginBottom: 4 }}>
            {resolveAlertTarget?.summary}
          </Typography.Paragraph>
          <Input.TextArea
            rows={3}
            value={resolveAlertNote}
            onChange={e => setResolveAlertNote(e.target.value)}
            placeholder="请填写核验依据与处理说明（必填）"
          />
        </Space>
      </Modal>

      {/* 单人受控查看完整身份证号弹窗（强审计、切换/关闭清空） */}
      <Modal
        open={revealTarget !== null}
        centered
        title={
          revealTarget
            ? `受控查看完整身份证号 · ${revealTarget.person_name}（${revealTarget.employee_no || revealTarget.person_id}）`
            : '受控查看完整身份证号'
        }
        onCancel={closeRevealModal}
        footer={
          revealedId && revealTarget && revealedId.personId === revealTarget.person_id ? (
            <Button type="primary" onClick={closeRevealModal}>
              隐藏并关闭
            </Button>
          ) : (
            <Space>
              <Button onClick={closeRevealModal}>取消</Button>
              <Button
                type="primary"
                danger
                loading={revealBusy}
                disabled={!revealReason.trim()}
                onClick={async () => {
                  if (!revealTarget || !revealReason.trim()) return;
                  const targetPid = revealTarget.person_id;
                  const seq = ++revealSeqRef.current;
                  revealCtrlRef.current?.abort();
                  const ctrl = new AbortController();
                  revealCtrlRef.current = ctrl;
                  setRevealBusy(true);
                  setRevealError(null);
                  try {
                    const res = await payrollApi.revealSensitive(
                      targetPid,
                      {
                        fields: ['id_number'],
                        reason: revealReason.trim(),
                      },
                      ctrl.signal,
                    );
                    if (ctrl.signal.aborted || revealSeqRef.current !== seq) return;
                    setRevealedId({ personId: targetPid, data: res });
                  } catch (err) {
                    if (ctrl.signal.aborted || revealSeqRef.current !== seq) return;
                    setRevealError(getErrMsg(err, '查看完整身份证号失败，请检查授权'));
                  } finally {
                    if (!ctrl.signal.aborted && revealSeqRef.current === seq) {
                      setRevealBusy(false);
                    }
                  }
                }}
              >
                确认查看明文
              </Button>
            </Space>
          )
        }
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="warning"
            showIcon
            title="本次查看完整身份证号将立即写入不可变薪资敏感审计日志（不记录明文），关闭弹窗或切换页签后将自动清空展示。"
          />
          {revealError && <Alert type="error" showIcon title={revealError} />}
          {revealedId && revealTarget && revealedId.personId === revealTarget.person_id ? (
            <Descriptions bordered size="small" column={1}>
              <Descriptions.Item label="员工">
                {`${revealTarget.person_name}（${revealTarget.employee_no || revealTarget.person_id}）`}
              </Descriptions.Item>
              <Descriptions.Item label="完整身份证号">
                {revealedId.data.id_number_plain ? (
                  <Typography.Text copyable={{ text: revealedId.data.id_number_plain }}>
                    {revealedId.data.id_number_plain}
                  </Typography.Text>
                ) : (
                  <Typography.Text type="secondary">未登记加密身份证号</Typography.Text>
                )}
              </Descriptions.Item>
              <Descriptions.Item label="审计留痕">已登记敏感查看审计日志</Descriptions.Item>
            </Descriptions>
          ) : (
            <Input.TextArea
              rows={2}
              maxLength={500}
              value={revealReason}
              onChange={e => setRevealReason(e.target.value)}
              placeholder="必填：请输入查看完整身份证号的业务原因（如：社保网报核对参保人证件号）"
            />
          )}
        </Space>
      </Modal>

      {/* 明文证件申报导出确认弹窗（强审计留痕） */}
      <Modal
        open={plaintextExportOpen}
        title="导出申报 CSV（含明文身份证号）"
        okText="确认导出明文"
        okButtonProps={{ danger: true }}
        onCancel={() => setPlaintextExportOpen(false)}
        onOk={() => void handleExportTasks(true, plaintextExportReason)}
        confirmLoading={actionBusy}
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="warning"
            showIcon
            title="敏感数据导出提示"
            description="本次导出将解密员工明文身份证号供社保网报系统申报使用，系统将强制写入不可变敏感导出审计日志（含导出人、时间与文件哈希）。"
          />
          <div>
            <Typography.Text strong>导出用途说明（选填，将写入敏感审计日志）：</Typography.Text>
            <Input
              style={{ marginTop: 6 }}
              maxLength={200}
              value={plaintextExportReason}
              onChange={e => setPlaintextExportReason(e.target.value)}
              placeholder={`如：${month} 社保网报系统增减员批量导入`}
            />
          </div>
        </Space>
      </Modal>
    </>
  );
}
