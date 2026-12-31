import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  DatePicker,
  Form,
  Grid,
  Input,
  InputNumber,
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
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import {
  CalculatorOutlined,
  CheckCircleOutlined,
  DownloadOutlined,
  EditOutlined,
  PlusOutlined,
  SyncOutlined,
  UploadOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { ClampedCellText, ScrollableListPage } from '@mmos/ui';
import { formatPayrollYuan } from './presentation';
import {
  commissionsApi,
  triggerCommissionCsvDownload,
  type CommissionFinalResultOut,
  type CommissionImportPreviewOut,
  type CommissionImportRowOut,
  type CommissionOverviewOut,
  type CommissionPreviewErrorOut,
  type CommissionResultsListOut,
  type PmLossEntryOut,
  type PmLossListOut,
  type PmLossOpeningImportOut,
  type PmLossPersonOptionOut,
  type PositiveManagerPoolOut,
  type PositiveManagerPoolRowOut,
} from './commissionsApi';

const { Text } = Typography;

function renderRemarks(text: string | null) {
  if (!text?.trim()) return '—';
  return (
    <Tooltip title={<div className="erp-clamped-cell-tooltip">{text}</div>} trigger={['hover', 'focus', 'click']}>
      <div tabIndex={0}><ClampedCellText text={text} lines={1} tooltip={false} /></div>
    </Tooltip>
  );
}

type ActiveTab = 'results' | 'pm-losses' | 'pool';

function parseMonthFromSearch(searchStr: string): string | null {
  const param = new URLSearchParams(searchStr).get('month');
  return param && /^\d{4}-\d{2}$/.test(param) ? param : null;
}

function parseTabFromSearch(searchStr: string): ActiveTab | null {
  const param = new URLSearchParams(searchStr).get('tab');
  if (param === 'results' || param === 'pm-losses' || param === 'pool') {
    return param;
  }
  return null;
}

function initialMonthFromUrl(searchStr?: string): string {
  return parseMonthFromSearch(searchStr ?? window.location.search) ?? dayjs().format('YYYY-MM');
}

function initialTabFromUrl(searchStr?: string): ActiveTab {
  return parseTabFromSearch(searchStr ?? window.location.search) ?? 'results';
}

function errorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

const CATEGORY_TAG_COLORS: Record<string, string> = {
  MANAGER: 'blue',
  ASSISTANT: 'cyan',
  QA: 'purple',
};

const HIT_SOURCE_COLORS: Record<string, string> = {
  FINANCE_COMMISSION: 'green',
  OFFER_GUARANTEE: 'gold',
  GUARANTEE_NO_PROJECT: 'orange',
};

interface CommissionsWorkbenchPageProps {
  search?: string;
}

export default function CommissionsWorkbenchPage({ search }: CommissionsWorkbenchPageProps = {}) {
  const screens = Grid.useBreakpoint();
  const [month, setMonth] = useState<string>(() => initialMonthFromUrl(search));
  const [activeTab, setActiveTab] = useState<ActiveTab>(() => initialTabFromUrl(search));

  const [overview, setOverview] = useState<CommissionOverviewOut | null>(null);
  const [resultsData, setResultsData] = useState<CommissionResultsListOut | null>(null);
  const [pmLossesData, setPmLossesData] = useState<PmLossListOut | null>(null);
  const [poolData, setPoolData] = useState<PositiveManagerPoolOut | null>(null);

  const [loading, setLoading] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  // Tab 1 filters
  const [selectedBatchId, setSelectedBatchId] = useState<number | undefined>(undefined);
  const [categoryFilter, setCategoryFilter] = useState<string>('');
  const [hitSourceFilter, setHitSourceFilter] = useState<string>('');
  const [onlyLossAlerts, setOnlyLossAlerts] = useState<boolean>(false);
  const [resultSearchInput, setResultSearchInput] = useState<string>('');
  const [resultSearch, setResultSearch] = useState<string>('');
  const [resultPage, setResultPage] = useState(1);
  const [resultPageSize, setResultPageSize] = useState(20);
  const scrollBody = useRef<HTMLDivElement>(null);

  // Tab 2 filters
  const [lossSearchInput, setLossSearchInput] = useState<string>('');
  const [lossSearch, setLossSearch] = useState<string>('');
  const [onlyUnsettled, setOnlyUnsettled] = useState<boolean>(false);

  // Finance workbook preview-then-confirm modal
  const [importModalOpen, setImportModalOpen] = useState(false);
  const previewVersion = useRef(0);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importNote, setImportNote] = useState('');
  const [importPreview, setImportPreview] = useState<CommissionImportPreviewOut | null>(null);
  const [importError, setImportError] = useState<string | null>(null);

  // Row remarks modal
  const [remarksTarget, setRemarksTarget] = useState<{
    rowId: number;
    personName: string;
    remarks: string;
  } | null>(null);
  const [remarksForm] = Form.useForm<{ remarks: string }>();

  // Loss alert ack modal
  const [ackTarget, setAckTarget] = useState<{
    rowId: number;
    personName: string;
    unsettledBalance: string;
    note: string;
  } | null>(null);
  const [ackForm] = Form.useForm<{ note: string }>();

  // PM loss opening import modal
  const [openingModalOpen, setOpeningModalOpen] = useState(false);
  const [openingFile, setOpeningFile] = useState<File | null>(null);
  const [openingNote, setOpeningNote] = useState('');
  const [openingResult, setOpeningResult] = useState<PmLossOpeningImportOut | null>(null);
  const [openingError, setOpeningError] = useState<string | null>(null);

  // PM loss manual save modal
  const [lossModalOpen, setLossModalOpen] = useState(false);
  const [editingLoss, setEditingLoss] = useState<PmLossEntryOut | null>(null);
  const [personOptions, setPersonOptions] = useState<PmLossPersonOptionOut[]>([]);
  const [selectedPersonOption, setSelectedPersonOption] = useState<PmLossPersonOptionOut | null>(
    null,
  );
  const [personOptionsLoading, setPersonOptionsLoading] = useState(false);
  const [lossFormError, setLossFormError] = useState<string | null>(null);
  const [lossForm] = Form.useForm<{
    person_id: number;
    opening_balance?: number | null;
    new_loss_amount: number;
    offset_amount: number;
    basis_note: string;
  }>();

  const watchedPersonId = Form.useWatch('person_id', lossForm);
  const watchedOpening = Form.useWatch('opening_balance', lossForm);
  const watchedNewLoss = Form.useWatch('new_loss_amount', lossForm);
  const watchedOffset = Form.useWatch('offset_amount', lossForm);

  const computedEndingPreview = useMemo(() => {
    let opening: number;
    if (watchedOpening !== undefined && watchedOpening !== null) {
      opening = Number(watchedOpening);
    } else if (editingLoss) {
      opening = Number(editingLoss.opening_balance);
    } else {
      const matchedOpt =
        personOptions.find((item) => item.person_id === watchedPersonId) ??
        (selectedPersonOption?.person_id === watchedPersonId ? selectedPersonOption : null);
      opening = Number(matchedOpt?.previous_ending_balance ?? 0);
    }
    const added = Number(watchedNewLoss ?? 0);
    const offset = Number(watchedOffset ?? 0);
    if (Number.isNaN(opening) || Number.isNaN(added) || Number.isNaN(offset)) return '0.00';
    return Math.max(opening + added - offset, 0).toFixed(2);
  }, [
    watchedOpening,
    watchedNewLoss,
    watchedOffset,
    watchedPersonId,
    editingLoss,
    personOptions,
    selectedPersonOption,
  ]);

  const mergedPersonOptions = useMemo(() => {
    if (
      selectedPersonOption &&
      !personOptions.some((item) => item.person_id === selectedPersonOption.person_id)
    ) {
      return [selectedPersonOption, ...personOptions];
    }
    return personOptions;
  }, [personOptions, selectedPersonOption]);

  const canManage = overview?.capabilities.can_manage ?? false;

  const abortRef = useRef<AbortController | null>(null);
  const resultsAbortRef = useRef<AbortController | null>(null);
  const lossesAbortRef = useRef<AbortController | null>(null);
  const personSearchAbortRef = useRef<AbortController | null>(null);
  const personSearchTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
      resultsAbortRef.current?.abort();
      lossesAbortRef.current?.abort();
      personSearchAbortRef.current?.abort();
      if (personSearchTimerRef.current !== null) {
        window.clearTimeout(personSearchTimerRef.current);
      }
    };
  }, []);

  const loadAll = useCallback(
    async (
      targetMonth = month,
      overrides?: {
        batchId?: number | undefined;
        category?: string;
        hitSource?: string;
        onlyAlerts?: boolean;
        searchText?: string;
        lossSearchText?: string;
        onlyUnsettledFlag?: boolean;
      },
    ) => {
      abortRef.current?.abort();
      resultsAbortRef.current?.abort();
      lossesAbortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setLoading(true);
      setPageError(null);

      const qBatchId = overrides && 'batchId' in overrides ? overrides.batchId : selectedBatchId;
      const qCategory = overrides?.category ?? categoryFilter;
      const qHitSource = overrides?.hitSource ?? hitSourceFilter;
      const qOnlyAlerts = overrides?.onlyAlerts ?? onlyLossAlerts;
      const qSearch = overrides?.searchText ?? resultSearch;
      const qLossSearch = overrides?.lossSearchText ?? lossSearch;
      const qOnlyUnsettled = overrides?.onlyUnsettledFlag ?? onlyUnsettled;

      try {
        const [ov, res, losses, pool] = await Promise.all([
          commissionsApi.overview(targetMonth, ctrl.signal),
          commissionsApi.results(
            {
              month: targetMonth,
              ...(qBatchId ? { batch_id: qBatchId } : {}),
              ...(qCategory ? { person_category: qCategory } : {}),
              ...(qHitSource ? { hit_source: qHitSource } : {}),
              ...(qSearch ? { search: qSearch } : {}),
              only_loss_alerts: qOnlyAlerts,
            },
            ctrl.signal,
          ),
          commissionsApi.pmLosses(
            {
              month: targetMonth,
              ...(qLossSearch ? { search: qLossSearch } : {}),
              only_unsettled: qOnlyUnsettled,
            },
            ctrl.signal,
          ),
          commissionsApi.positiveManagerPool(targetMonth, ctrl.signal),
        ]);
        if (ctrl.signal.aborted) return;
        setOverview(ov);
        setResultsData(res);
        setPmLossesData(losses);
        setPoolData(pool);
      } catch (err) {
        if (ctrl.signal.aborted) return;
        setPageError(errorMessage(err, '加载提成与保底数据失败'));
      } finally {
        if (!ctrl.signal.aborted) setLoading(false);
      }
    },
    [
      month,
      selectedBatchId,
      categoryFilter,
      hitSourceFilter,
      onlyLossAlerts,
      resultSearch,
      lossSearch,
      onlyUnsettled,
    ],
  );

  const activeFiltersRef = useRef({
    categoryFilter,
    hitSourceFilter,
    onlyLossAlerts,
    resultSearch,
    lossSearch,
    onlyUnsettled,
  });
  useEffect(() => {
    activeFiltersRef.current = {
      categoryFilter,
      hitSourceFilter,
      onlyLossAlerts,
      resultSearch,
      lossSearch,
      onlyUnsettled,
    };
  }, [categoryFilter, hitSourceFilter, onlyLossAlerts, resultSearch, lossSearch, onlyUnsettled]);

  // 仅在切换月份时整页重载，沿用当前激活筛选并清空跨月批次号，避免下拉框与表格展示不一致
  useEffect(() => {
    let active = true;
    abortRef.current?.abort();
    resultsAbortRef.current?.abort();
    lossesAbortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    void Promise.resolve().then(async () => {
      if (!active) return;
      const f = activeFiltersRef.current;
      setLoading(true);
      setPageError(null);
      try {
        const [ov, res, losses, pool] = await Promise.all([
          commissionsApi.overview(month, ctrl.signal),
          commissionsApi.results(
            {
              month,
              ...(f.categoryFilter ? { person_category: f.categoryFilter } : {}),
              ...(f.hitSourceFilter ? { hit_source: f.hitSourceFilter } : {}),
              ...(f.resultSearch ? { search: f.resultSearch } : {}),
              only_loss_alerts: f.onlyLossAlerts,
            },
            ctrl.signal,
          ),
          commissionsApi.pmLosses(
            {
              month,
              ...(f.lossSearch ? { search: f.lossSearch } : {}),
              only_unsettled: f.onlyUnsettled,
            },
            ctrl.signal,
          ),
          commissionsApi.positiveManagerPool(month, ctrl.signal),
        ]);
        if (!active || ctrl.signal.aborted) return;
        setOverview(ov);
        setResultsData(res);
        setPmLossesData(losses);
        setPoolData(pool);
      } catch (err) {
        if (!active || ctrl.signal.aborted) return;
        setPageError(errorMessage(err, '加载提成与保底数据失败'));
      } finally {
        if (active && !ctrl.signal.aborted) setLoading(false);
      }
    });
    return () => {
      active = false;
      ctrl.abort();
    };
  }, [month]);

  const refreshResultsOnly = async (next: {
    batchId?: number | undefined;
    category?: string;
    hitSource?: string;
    onlyAlerts?: boolean;
    searchText?: string;
  }) => {
    resultsAbortRef.current?.abort();
    const ctrl = new AbortController();
    resultsAbortRef.current = ctrl;
    setResultPage(1);
    setLoading(true);
    setPageError(null);
    const qBatchId = 'batchId' in next ? next.batchId : selectedBatchId;
    const qCategory = next.category ?? categoryFilter;
    const qHitSource = next.hitSource ?? hitSourceFilter;
    const qOnlyAlerts = next.onlyAlerts ?? onlyLossAlerts;
    const qSearch = next.searchText ?? resultSearch;
    try {
      const res = await commissionsApi.results(
        {
          month,
          ...(qBatchId ? { batch_id: qBatchId } : {}),
          ...(qCategory ? { person_category: qCategory } : {}),
          ...(qHitSource ? { hit_source: qHitSource } : {}),
          ...(qSearch ? { search: qSearch } : {}),
          only_loss_alerts: qOnlyAlerts,
        },
        ctrl.signal,
      );
      if (ctrl.signal.aborted) return;
      setResultsData(res);
    } catch (err) {
      if (ctrl.signal.aborted) return;
      setPageError(errorMessage(err, '查询提成核算结果失败'));
    } finally {
      if (!ctrl.signal.aborted) setLoading(false);
    }
  };

  const refreshLossesOnly = async (next: { searchText?: string; onlyUnsettledFlag?: boolean }) => {
    lossesAbortRef.current?.abort();
    const ctrl = new AbortController();
    lossesAbortRef.current = ctrl;
    setLoading(true);
    setPageError(null);
    const qSearch = next.searchText ?? lossSearch;
    const qUnsettled = next.onlyUnsettledFlag ?? onlyUnsettled;
    try {
      const losses = await commissionsApi.pmLosses(
        {
          month,
          ...(qSearch ? { search: qSearch } : {}),
          only_unsettled: qUnsettled,
        },
        ctrl.signal,
      );
      if (ctrl.signal.aborted) return;
      setPmLossesData(losses);
    } catch (err) {
      if (ctrl.signal.aborted) return;
      setPageError(errorMessage(err, '查询 PM 历史亏损台账失败'));
    } finally {
      if (!ctrl.signal.aborted) setLoading(false);
    }
  };

  // -------------------------------------------------------------------------
  // Actions
  // -------------------------------------------------------------------------

  const openImportModal = () => {
    previewVersion.current++;
    setImportFile(null);
    setImportNote('');
    setImportPreview(null);
    setImportError(null);
    setImportModalOpen(true);
  };

  const handlePreviewImport = async () => {
    if (!importFile) {
      setImportError('请先选择财务提成核算表（.xlsx 或 .csv）');
      return;
    }
    const version = ++previewVersion.current;
    setBusyAction('preview-import');
    setImportPreview(null);
    setImportError(null);
    try {
      const preview = await commissionsApi.previewImport(month, importFile);
      if (version !== previewVersion.current) return;
      setImportPreview(preview);
      if (preview.error_count > 0) {
        message.warning(`预检发现 ${preview.error_count} 处异常，请修正表格后再重新上传`);
      } else {
        message.success(
          `预检通过：共 ${preview.valid_rows} 条，提成合计 ${formatPayrollYuan(preview.total_commission)}，请核对后点击确认入库`,
        );
      }
    } catch (err) {
      if (version !== previewVersion.current) return;
      setImportPreview(null);
      setImportError(errorMessage(err, '预检财务提成表失败'));
    } finally {
      setBusyAction(null);
    }
  };

  const handleConfirmImport = async () => {
    if (!importFile || !importPreview?.can_confirm || importPreview.month !== month || busyAction) return;
    setBusyAction('confirm-import');
    setImportError(null);
    try {
      const confirmed = await commissionsApi.confirmImport(month, importFile, importNote);
      message.success(
        `已入库第 ${confirmed.batch.batch_version} 版提成表（共 ${confirmed.batch.row_count} 条，合计 ${formatPayrollYuan(confirmed.batch.total_commission)}）`,
      );
      setImportModalOpen(false);
      setSelectedBatchId(undefined);
      setResultPage(1);
      await loadAll(month, { batchId: undefined });
    } catch (err) {
      setImportError(errorMessage(err, '确认入库失败'));
    } finally {
      setBusyAction(null);
    }
  };

  const handleCalculate = async () => {
    setBusyAction('calculate');
    setPageError(null);
    try {
      const out = await commissionsApi.calculate(month);
      setResultPage(1);
      message.success(
        `${out.month} 保底就高核算完成：共 ${out.result_count} 人（当月工作日 ${out.month_working_days} 天），命中保底 ${out.guarantee_hit_count} 人，最终提成合计 ${formatPayrollYuan(out.total_final_commission)}`,
      );
      await loadAll(month);
    } catch (err) {
      const msg = errorMessage(err, '执行保底就高核算失败');
      setPageError(msg);
      message.error(msg);
    } finally {
      setBusyAction(null);
    }
  };

  const handleExportFinal = async () => {
    setBusyAction('export-final');
    try {
      const out = await commissionsApi.exportFinalCsv(month);
      triggerCommissionCsvDownload(out.filename, out.content_csv);
      message.success(`已导出 ${out.filename}（${out.row_count} 条记录）`);
    } catch (err) {
      message.error(errorMessage(err, '导出最终项目提成表失败'));
    } finally {
      setBusyAction(null);
    }
  };

  const handleExportPool = async () => {
    setBusyAction('export-pool');
    try {
      const out = await commissionsApi.exportPositiveManagerPoolCsv(month);
      triggerCommissionCsvDownload(out.filename, out.content_csv);
      message.success(`已导出 ${out.filename}（${out.row_count} 名经理）`);
    } catch (err) {
      message.error(errorMessage(err, '导出正提成经理名单失败'));
    } finally {
      setBusyAction(null);
    }
  };

  const openRemarksModal = (rowId: number, personName: string, currentRemarks: string) => {
    setRemarksTarget({ rowId, personName, remarks: currentRemarks });
    remarksForm.setFieldsValue({ remarks: currentRemarks });
  };

  const handleSaveRemarks = async () => {
    if (!remarksTarget) return;
    let values: { remarks: string };
    try {
      values = await remarksForm.validateFields();
    } catch {
      return;
    }
    setBusyAction('save-remarks');
    try {
      await commissionsApi.updateRowRemarks(remarksTarget.rowId, values.remarks ?? '');
      message.success(`已更新 ${remarksTarget.personName} 的调整说明`);
      setRemarksTarget(null);
      await loadAll(month);
    } catch (err) {
      message.error(errorMessage(err, '保存调整说明失败'));
    } finally {
      setBusyAction(null);
    }
  };

  const openAckModal = (
    rowId: number,
    personName: string,
    unsettledBalance: string,
    currentNote: string,
  ) => {
    setAckTarget({ rowId, personName, unsettledBalance, note: currentNote });
    ackForm.setFieldsValue({ note: currentNote });
  };

  const handleConfirmAck = async () => {
    if (!ackTarget) return;
    let values: { note: string };
    try {
      values = await ackForm.validateFields();
    } catch {
      return;
    }
    setBusyAction('ack-loss');
    try {
      await commissionsApi.acknowledgeLossAlert(ackTarget.rowId, values.note ?? '');
      message.success(`已确认复核 ${ackTarget.personName} 的历史亏损提醒`);
      setAckTarget(null);
      await loadAll(month);
    } catch (err) {
      message.error(errorMessage(err, '确认亏损提醒失败'));
    } finally {
      setBusyAction(null);
    }
  };

  const openOpeningImportModal = () => {
    setOpeningFile(null);
    setOpeningNote('');
    setOpeningResult(null);
    setOpeningError(null);
    setOpeningModalOpen(true);
  };

  const handleOpeningImport = async () => {
    if (!openingFile) {
      setOpeningError('请先选择 PM 历史亏损期初底表（.xlsx 或 .csv）');
      return;
    }
    setBusyAction('opening-import');
    setOpeningError(null);
    try {
      const out = await commissionsApi.importPmLossOpening(month, openingFile, openingNote);
      setOpeningResult(out);
      if (out.error_count > 0) {
        message.warning(`整批已拦截未入库：发现 ${out.error_count} 处校验异常，请修正后重传`);
      } else {
        message.success(
          `期初亏损底表已导入：共 ${out.imported_count} 人，期初待抵扣合计 ${formatPayrollYuan(out.total_opening_balance)}`,
        );
        setOpeningModalOpen(false);
        await loadAll(month);
      }
    } catch (err) {
      setOpeningError(errorMessage(err, '导入期初亏损底表失败'));
    } finally {
      setBusyAction(null);
    }
  };

  const loadPersonOptions = async (searchText = '') => {
    personSearchAbortRef.current?.abort();
    const ctrl = new AbortController();
    personSearchAbortRef.current = ctrl;
    setPersonOptionsLoading(true);
    try {
      const out = await commissionsApi.pmLossPersonOptions(month, searchText, ctrl.signal);
      if (ctrl.signal.aborted) return;
      setPersonOptions(out.items);
    } catch (err) {
      if (ctrl.signal.aborted) return;
      setLossFormError(errorMessage(err, '加载员工列表失败'));
    } finally {
      if (!ctrl.signal.aborted) setPersonOptionsLoading(false);
    }
  };

  const handlePersonOptionSearch = (val: string) => {
    if (personSearchTimerRef.current !== null) {
      window.clearTimeout(personSearchTimerRef.current);
    }
    personSearchTimerRef.current = window.setTimeout(() => {
      void loadPersonOptions(val.trim());
    }, 250);
  };

  const openLossEntryModal = async (entry: PmLossEntryOut | null) => {
    setEditingLoss(entry);
    setSelectedPersonOption(null);
    setLossFormError(null);
    setLossModalOpen(true);
    if (entry) {
      lossForm.setFieldsValue({
        person_id: entry.person_id,
        opening_balance: Number(entry.opening_balance),
        new_loss_amount: Number(entry.new_loss_amount),
        offset_amount: Number(entry.offset_amount),
        basis_note: entry.basis_note,
      });
    } else {
      lossForm.resetFields();
      lossForm.setFieldsValue({
        new_loss_amount: 0,
        offset_amount: 0,
      });
      await loadPersonOptions();
    }
  };

  const handleLossPersonChange = (personId: number) => {
    const opt =
      mergedPersonOptions.find((item) => item.person_id === personId) ?? null;
    setSelectedPersonOption(opt);
    if (opt) {
      lossForm.setFieldValue('opening_balance', Number(opt.previous_ending_balance));
    }
  };

  const handleSaveLossEntry = async () => {
    let values: {
      person_id: number;
      opening_balance?: number | null;
      new_loss_amount: number;
      offset_amount: number;
      basis_note: string;
    };
    try {
      values = await lossForm.validateFields();
    } catch {
      return;
    }
    setBusyAction('save-loss');
    setLossFormError(null);
    try {
      await commissionsApi.savePmLossEntry({
        person_id: editingLoss ? editingLoss.person_id : values.person_id,
        month,
        opening_balance:
          values.opening_balance === undefined || values.opening_balance === null
            ? null
            : values.opening_balance,
        new_loss_amount: values.new_loss_amount ?? 0,
        offset_amount: values.offset_amount ?? 0,
        basis_note: values.basis_note.trim(),
        version: editingLoss ? editingLoss.version : null,
      });
      message.success('PM 历史亏损台账已保存，后续月份期初结余已同步重算');
      setLossModalOpen(false);
      await loadAll(month);
    } catch (err) {
      setLossFormError(errorMessage(err, '保存 PM 历史亏损记录失败'));
    } finally {
      setBusyAction(null);
    }
  };

  // -------------------------------------------------------------------------
  // Columns
  // -------------------------------------------------------------------------

  const errorColumns: ColumnsType<CommissionPreviewErrorOut> = [
    { title: '行号', dataIndex: 'row_no', width: 70 },
    { title: '员工编号', dataIndex: 'employee_no', width: 120, render: (v) => v || '—' },
    { title: '姓名', dataIndex: 'person_name', width: 110, render: (v) => v || '—' },
    { title: '字段', dataIndex: 'field', width: 110 },
    { title: '校验异常说明', dataIndex: 'message' },
  ];

  const finalResultColumns: ColumnsType<CommissionFinalResultOut> = [
    {
      title: '员工编号',
      dataIndex: 'employee_no',
      width: 172,
      fixed: screens.lg ? 'left' : undefined,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
    },
    {
      title: '姓名',
      dataIndex: 'person_name',
      width: 96,
      fixed: screens.lg ? 'left' : undefined,
      ellipsis: true,
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
    },
    {
      title: '人员类别',
      dataIndex: 'person_category_label',
      width: 96,
      render: (label, r) => (
        <Tag color={CATEGORY_TAG_COLORS[r.person_category] ?? 'default'}>{label}</Tag>
      ),
    },
    {
      title: '财务实得提成',
      dataIndex: 'finance_commission',
      width: 110,
      align: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: formatPayrollYuan,
    },
    {
      title: 'Offer月保底',
      dataIndex: 'offer_monthly_guarantee',
      width: 104,
      align: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: formatPayrollYuan,
    },
    {
      title: '保底截止日',
      dataIndex: 'offer_guarantee_until',
      width: 104,
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v) => v || '—',
    },
    {
      title: '工作日折算',
      key: 'workdays',
      width: 100,
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (_, r) =>
        r.month_working_days
          ? `${r.guarantee_working_days ?? 0} / ${r.month_working_days} 天`
          : '—',
    },
    {
      title: '当月应享保底',
      dataIndex: 'prorated_guarantee',
      width: 116,
      align: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v) => (Number(v) > 0 ? formatPayrollYuan(v) : '—'),
    },
    {
      title: '命中来源',
      dataIndex: 'hit_source_label',
      width: 120,
      render: (label, r) => (
        <Tag color={HIT_SOURCE_COLORS[r.hit_source] ?? 'default'}>{label}</Tag>
      ),
    },
    {
      title: '最终生效提成',
      dataIndex: 'final_commission',
      width: 120,
      align: 'right',
      render: (v) => <Text strong>{formatPayrollYuan(v)}</Text>,
    },
    {
      title: '历史亏损提醒',
      key: 'loss_alert',
      width: 280,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (_, r) => {
        if (!r.has_unsettled_loss_alert) return <Text type="secondary">无</Text>;
        return (
          <Space orientation="vertical" size={2} style={{ maxWidth: '100%' }}>
            <Tag
              icon={<WarningOutlined />}
              color={r.loss_alert_acknowledged ? 'default' : 'red'}
              style={{ whiteSpace: 'nowrap', marginInlineEnd: 0 }}
            >
              待抵扣 {formatPayrollYuan(r.unsettled_loss_balance)}
              {r.loss_alert_acknowledged ? '（已复核）' : '（未复核）'}
            </Tag>
            {r.loss_alert_ack_note ? (
              <Text type="secondary" ellipsis={{ tooltip: r.loss_alert_ack_note }} style={{ fontSize: 12, maxWidth: 256 }}>
                {r.loss_alert_ack_note}
              </Text>
            ) : null}
          </Space>
        );
      },
    },
    {
      title: '调整/备注说明',
      dataIndex: 'remarks',
      width: 220,
      fixed: screens.xxl ? ('right' as const) : undefined,
      ellipsis: true,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: renderRemarks,
    },
    ...(canManage
      ? [
          {
            title: '操作',
            key: 'actions',
            width: 196,
            fixed: screens.md ? 'right' as const : undefined,
            onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
            render: (_: unknown, r: CommissionFinalResultOut) => {
              const rowId = r.import_row_id;
              if (rowId == null) return '—';
              return (
                <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4, whiteSpace: 'nowrap' }}>
                  <Button
                    type="link"
                    size="small"
                    style={{ paddingInline: 4 }}
                    icon={<EditOutlined />}
                    onClick={() => openRemarksModal(rowId, r.person_name, r.remarks)}
                  >
                    备注
                  </Button>
                  {r.has_unsettled_loss_alert && (
                    <Button
                      type="link"
                      size="small"
                      style={{ paddingInline: 4 }}
                      icon={<CheckCircleOutlined />}
                      onClick={() => openAckModal(rowId, r.person_name, r.unsettled_loss_balance, r.loss_alert_ack_note)}
                    >
                      {r.loss_alert_acknowledged ? '改复核' : '确认复核'}
                    </Button>
                  )}
                </div>
              );
            },
          },
        ]
      : []),
  ];

  const selectedBatchMeta = overview?.batches.find((b) => b.id === selectedBatchId) ?? null;
  const isViewingSupersededBatch = Boolean(
    selectedBatchMeta && selectedBatchMeta.status !== 'ACTIVE',
  );

  const importRowColumns: ColumnsType<CommissionImportRowOut> = [
    { title: '源行号', dataIndex: 'source_row_no', width: 75 },
    {
      title: '员工编号',
      dataIndex: 'employee_no',
      width: 172,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
    },
    { title: '姓名', dataIndex: 'person_name', width: 115, ellipsis: true },
    {
      title: '人员类别',
      dataIndex: 'person_category_label',
      width: 105,
      render: (label, r) => (
        <Tag color={CATEGORY_TAG_COLORS[r.person_category] ?? 'default'}>{label}</Tag>
      ),
    },
    {
      title: '财务实得提成',
      dataIndex: 'finance_commission',
      width: 120,
      align: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (v) => <Text strong>{formatPayrollYuan(v)}</Text>,
    },
    {
      title: '历史亏损提醒',
      key: 'loss_alert',
      width: 280,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (_, r) => {
        if (!r.has_unsettled_loss_alert) return <Text type="secondary">无</Text>;
        return (
          <Tag
            icon={<WarningOutlined />}
            color={r.loss_alert_acknowledged ? 'default' : 'red'}
            style={{ whiteSpace: 'nowrap', marginInlineEnd: 0 }}
          >
            待抵扣 {formatPayrollYuan(r.unsettled_loss_snapshot)}
            {r.loss_alert_acknowledged ? '（已复核）' : '（未复核）'}
          </Tag>
        );
      },
    },
    {
      title: '调整/备注说明',
      dataIndex: 'remarks',
      width: 220,
      fixed: screens.xxl ? ('right' as const) : undefined,
      ellipsis: true,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: renderRemarks,
    },
    ...(canManage && !isViewingSupersededBatch
      ? [
          {
            title: '操作',
            key: 'actions',
            width: 196,
            fixed: screens.md ? 'right' as const : undefined,
            onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
            render: (_: unknown, r: CommissionImportRowOut) => (
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4, whiteSpace: 'nowrap' }}>
                <Button
                  type="link"
                  size="small"
                  style={{ paddingInline: 4 }}
                  icon={<EditOutlined />}
                  onClick={() => openRemarksModal(r.id, r.person_name, r.remarks)}
                >
                  备注
                </Button>
                {r.has_unsettled_loss_alert ? (
                  <Button
                    type="link"
                    size="small"
                    style={{ paddingInline: 4 }}
                    icon={<CheckCircleOutlined />}
                    onClick={() =>
                      openAckModal(
                        r.id,
                        r.person_name,
                        r.unsettled_loss_snapshot,
                        r.loss_alert_ack_note,
                      )
                    }
                  >
                    {r.loss_alert_acknowledged ? '改复核' : '确认复核'}
                  </Button>
                ) : null}
              </div>
            ),
          },
        ]
      : []),
  ];

  const pmLossColumns: ColumnsType<PmLossEntryOut> = [
    {
      title: '员工编号',
      dataIndex: 'employee_no',
      width: 172,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
    },
    { title: 'PM姓名', dataIndex: 'person_name', width: 105 },
    { title: '归属月', dataIndex: 'month', width: 95 },
    {
      title: '期初待抵扣亏损',
      dataIndex: 'opening_balance',
      width: 135,
      align: 'right',
      render: formatPayrollYuan,
    },
    {
      title: '本月新增亏损',
      dataIndex: 'new_loss_amount',
      width: 125,
      align: 'right',
      render: (v) => (Number(v) > 0 ? <Text type="danger">{formatPayrollYuan(v)}</Text> : formatPayrollYuan(v)),
    },
    {
      title: '本月已抵扣',
      dataIndex: 'offset_amount',
      width: 120,
      align: 'right',
      render: (v) => (Number(v) > 0 ? <Text type="success">{formatPayrollYuan(v)}</Text> : formatPayrollYuan(v)),
    },
    {
      title: '期末待抵扣结余',
      dataIndex: 'ending_balance',
      width: 140,
      align: 'right',
      render: (v) =>
        Number(v) > 0 ? (
          <Tag color="red">{formatPayrollYuan(v)}</Tag>
        ) : (
          <Tag color="green">¥0.00（已结清）</Tag>
        ),
    },
    {
      title: '依据说明',
      dataIndex: 'basis_note',
      width: 240,
      render: (v) => <ClampedCellText text={v} lines={2} />,
    },
    {
      title: '来源',
      dataIndex: 'source_type_label',
      width: 95,
      render: (v, r) => <Tag color={r.source_type === 'OPENING_IMPORT' ? 'blue' : 'default'}>{v}</Tag>,
    },
    {
      title: '最近更新',
      key: 'updated',
      width: 170,
      render: (_, r) => `${r.updated_by_name || '—'} · ${dayjs(r.updated_at).format('MM-DD HH:mm')}`,
    },
    ...(canManage
      ? [
          {
            title: '操作',
            key: 'actions',
            width: 80,
            fixed: 'right' as const,
            render: (_: unknown, r: PmLossEntryOut) => (
              <Button
                type="link"
                size="small"
                icon={<EditOutlined />}
                onClick={() => void openLossEntryModal(r)}
              >
                编辑
              </Button>
            ),
          },
        ]
      : []),
  ];

  const poolColumns: ColumnsType<PositiveManagerPoolRowOut> = [
    { title: '排名', dataIndex: 'rank', width: 70, align: 'center' },
    {
      title: '员工编号',
      dataIndex: 'employee_no',
      width: 172,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
    },
    { title: '项目经理姓名', dataIndex: 'person_name', width: 120 },
    {
      title: '财务实得提成',
      dataIndex: 'finance_commission',
      width: 180,
      align: 'right',
      render: (v) => <Text strong>{formatPayrollYuan(v)}</Text>,
    },
    {
      title: '保底就高后最终提成',
      dataIndex: 'final_commission',
      width: 160,
      align: 'right',
      render: formatPayrollYuan,
    },
    {
      title: '命中来源',
      dataIndex: 'hit_source_label',
      width: 130,
      render: (label, r) => (
        <Tag color={HIT_SOURCE_COLORS[r.hit_source] ?? 'default'}>{label}</Tag>
      ),
    },
    {
      title: '历史亏损提醒',
      key: 'loss_alert',
      width: 160,
      render: (_, r) =>
        r.has_unsettled_loss_alert ? (
          <Tag color="red">待抵扣 {formatPayrollYuan(r.unsettled_loss_balance)}</Tag>
        ) : (
          <Text type="secondary">无</Text>
        ),
    },
    {
      title: '备注',
      dataIndex: 'remarks',
      render: (v) => (v ? <ClampedCellText text={v} lines={2} /> : '—'),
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
          if (d) {
            const nextMonth = d.format('YYYY-MM');
            setSelectedBatchId(undefined);
            setResultPage(1);
            previewVersion.current++;
            setImportPreview(null);
            setMonth(nextMonth);
          }
        }}
      />
      <Button icon={<SyncOutlined />} loading={loading} onClick={() => void loadAll(month)}>
        刷新台账
      </Button>
      {canManage ? (
        <>
          <Button icon={<UploadOutlined />} onClick={openImportModal}>
            导入财务提成表
          </Button>
          <Button
            type="primary"
            icon={<CalculatorOutlined />}
            loading={busyAction === 'calculate'}
            onClick={() => void handleCalculate()}
          >
            执行保底就高核算
          </Button>
        </>
      ) : null}
    </Space>
  );

  const showingFinalTable =
    Boolean(resultsData?.has_final_results) &&
    (!selectedBatchId || selectedBatchId === overview?.active_batch?.id);
  const resultCount = (showingFinalTable ? resultsData?.items : resultsData?.import_rows)?.length ?? 0;
  const currentPage = Math.min(resultPage, Math.max(1, Math.ceil(resultCount / resultPageSize)));
  const firstRow = (currentPage - 1) * resultPageSize;

  return (
    <>
      <ScrollableListPage
        title="提成与保底"
        activeKey={activeTab}
        onTabChange={(k) => setActiveTab(k as ActiveTab)}
        tabs={[
          {
            key: 'results',
            label: `财务提成与保底就高 (${resultCount})`,
          },
          {
            key: 'pm-losses',
            label: `PM历史亏损台账${(pmLossesData?.unsettled_count ?? 0) > 0 ? `（未结 ${pmLossesData?.unsettled_count}）` : ''}`,
          },
          {
            key: 'pool',
            label: `正提成经理名单 (${poolData?.total ?? 0})`,
          },
        ]}
        actions={headerControls}
        footer={activeTab === 'results' && resultCount > 0 ? (
          <Pagination
            size="small"
            disabled={loading}
            simple={screens.xs}
            showSizeChanger={screens.xs ? false : undefined}
            current={currentPage}
            pageSize={resultPageSize}
            total={resultCount}
            showTotal={total => `共 ${total} 条${showingFinalTable ? '核算结果' : '导入明细'}`}
            onChange={(page, size) => {
              setResultPage(page);
              setResultPageSize(size);
              if (scrollBody.current) scrollBody.current.scrollTop = 0;
            }}
          />
        ) : null}
        filters={
          <Row gutter={[12, 12]}>
            <Col xs={12} sm={12} md={6}>
              <Card size="small" style={{ height: '100%' }}>
                <Statistic
                  title="财务实得提成合计"
                  value={overview?.total_finance_commission ?? '0.00'}
                  prefix="¥"
                  precision={2}
                  styles={{ content: { fontSize: 18, whiteSpace: 'nowrap' } }}
                />
                <Text type="secondary" style={{ fontSize: 12, display: 'block', marginTop: 4 }}>
                  {overview?.active_batch ? `当前版本 V${overview.active_batch.batch_version}` : '尚未导入'}
                </Text>
              </Card>
            </Col>
            <Col xs={12} sm={12} md={6}>
              <Card size="small" style={{ height: '100%' }}>
                <Statistic
                  title="保底就高后最终提成"
                  value={overview?.total_final_commission ?? '0.00'}
                  prefix="¥"
                  precision={2}
                  styles={{ content: { fontSize: 18, whiteSpace: 'nowrap' } }}
                />
                <Text type="secondary" style={{ fontSize: 12, display: 'block', marginTop: 4 }}>
                  {`保底 ${overview?.guarantee_hit_count ?? 0} / 未带项目 ${overview?.guarantee_no_project_count ?? 0}`}
                </Text>
              </Card>
            </Col>
            <Col xs={12} sm={12} md={6}>
              <Card size="small" style={{ height: '100%' }}>
                <Statistic
                  title="未结亏损对账提醒"
                  value={overview?.unsettled_loss_alert_count ?? 0}
                  suffix="条"
                  styles={{
                    content: {
                      fontSize: 18,
                      whiteSpace: 'nowrap',
                      color: (overview?.unacknowledged_loss_alert_count ?? 0) > 0 ? '#cf1322' : undefined,
                    },
                  }}
                />
                <Text type="secondary" style={{ fontSize: 12, display: 'block', marginTop: 4 }}>
                  {`待复核 ${overview?.unacknowledged_loss_alert_count ?? 0} 条`}
                </Text>
              </Card>
            </Col>
            <Col xs={12} sm={12} md={6}>
              <Card size="small" style={{ height: '100%' }}>
                <Statistic
                  title="正提成经理名单"
                  value={overview?.positive_manager_pool_count ?? 0}
                  suffix="人"
                  styles={{ content: { fontSize: 18, whiteSpace: 'nowrap' } }}
                />
                <Text
                  type="secondary"
                  ellipsis={{ tooltip: '供人事核验及职能经理均值核算' }}
                  style={{ fontSize: 12, display: 'block', marginTop: 4 }}
                >
                  供人事核验及职能经理均值核算
                </Text>
              </Card>
            </Col>
          </Row>
        }
      >
        <div
          ref={scrollBody}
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
                title="操作或加载失败"
                description={pageError}
              />
            ) : null}

            {activeTab === 'results' ? (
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
                  title="财务《项目提成核算表》汇总页导入的净提成已由财务线下完成亏损抵扣；系统仅对存在未结历史亏损的经理输出对账提醒，严禁对财务实得提成做二次重复扣减。Offer 保底按当月公司工作日历精确折算并就高生效。"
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
                      placeholder="当前生效批次"
                      style={{ width: 220 }}
                      value={selectedBatchId}
                      onChange={(v) => {
                        setSelectedBatchId(v);
                        void refreshResultsOnly({ batchId: v });
                      }}
                      options={(overview?.batches ?? []).map((b) => ({
                        value: b.id,
                        label: `V${b.batch_version} ${b.status === 'ACTIVE' ? '(当前生效)' : '(已替代)'} · ${b.row_count}条`,
                      }))}
                    />
                    <Select
                      allowClear
                      placeholder="人员类别"
                      style={{ width: 130 }}
                      value={categoryFilter || undefined}
                      onChange={(v) => {
                        const next = v ?? '';
                        setCategoryFilter(next);
                        void refreshResultsOnly({ category: next });
                      }}
                      options={[
                        { value: 'MANAGER', label: '经理（PM）' },
                        { value: 'ASSISTANT', label: '助理（PA）' },
                        { value: 'QA', label: '质检' },
                      ]}
                    />
                    <Select
                      allowClear
                      disabled={!showingFinalTable}
                      placeholder="命中来源"
                      style={{ width: 155 }}
                      value={hitSourceFilter || undefined}
                      onChange={(v) => {
                        const next = v ?? '';
                        setHitSourceFilter(next);
                        void refreshResultsOnly({ hitSource: next });
                      }}
                      options={[
                        { value: 'FINANCE_COMMISSION', label: '取财务提成' },
                        { value: 'OFFER_GUARANTEE', label: '取Offer保底' },
                        { value: 'GUARANTEE_NO_PROJECT', label: '未带项目直发保底' },
                      ]}
                    />
                    <Space size={6}>
                      <Switch
                        size="small"
                        checked={onlyLossAlerts}
                        onChange={(checked) => {
                          setOnlyLossAlerts(checked);
                          void refreshResultsOnly({ onlyAlerts: checked });
                        }}
                      />
                      <Text>仅看亏损提醒</Text>
                    </Space>
                    <Input.Search
                      allowClear
                      placeholder="搜姓名 / 工号 / 备注"
                      style={{ width: 210 }}
                      value={resultSearchInput}
                      onChange={(e) => {
                        const val = e.target.value;
                        setResultSearchInput(val);
                        if (!val && resultSearch) {
                          setResultSearch('');
                          void refreshResultsOnly({ searchText: '' });
                        }
                      }}
                      onSearch={(val) => {
                        setResultSearch(val);
                        void refreshResultsOnly({ searchText: val });
                      }}
                    />
                  </Space>
                  <Space wrap>
                    <Button
                      icon={<DownloadOutlined />}
                      loading={busyAction === 'export-final'}
                      disabled={!overview?.has_final_results}
                      onClick={() => void handleExportFinal()}
                    >
                      导出最终项目提成表
                    </Button>
                  </Space>
                </div>

                {showingFinalTable ? (
                  <Table
                    rowKey="id"
                    size="small"
                    loading={loading}
                    columns={finalResultColumns}
                    dataSource={resultsData?.items.slice(firstRow, firstRow + resultPageSize)}
                    scroll={{ x: canManage ? 1980 : 1800 }}
                    pagination={false}
                  />
                ) : (
                  <>
                    {selectedBatchId && selectedBatchId !== overview?.active_batch?.id ? (
                      <Alert
                        type="warning"
                        showIcon
                        title="当前正在查看历史已替代导入批次的原始明细（仅供追溯审计）。"
                      />
                    ) : resultsData?.import_rows?.length ? (
                      <Alert
                        type="warning"
                        showIcon
                        title="已导入财务提成明细，尚未执行当月 Offer 保底就高核算。请点击右上角「执行保底就高核算」生成最终生效提成与正提成经理名单。"
                      />
                    ) : null}
                    <Table
                      rowKey="id"
                      size="small"
                      loading={loading}
                      columns={importRowColumns}
                      dataSource={resultsData?.import_rows.slice(firstRow, firstRow + resultPageSize)}
                      scroll={{ x: 1360 }}
                      pagination={false}
                    />
                  </>
                )}
              </div>
            ) : null}

            {activeTab === 'pm-losses' ? (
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
                  type="warning"
                  showIcon
                  title="独立亏损结转红线：PM 历史亏损台账仅用于记录历史未结亏损结转与对账提醒，绝不对财务导入的净提成做二次重复扣减。期末待抵扣结余 = 期初 + 本月新增 − 本月抵扣，最低为 0。"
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
                    <Input.Search
                      allowClear
                      placeholder="搜 PM 姓名 / 工号 / 依据说明"
                      style={{ width: 240 }}
                      value={lossSearchInput}
                      onChange={(e) => {
                        const val = e.target.value;
                        setLossSearchInput(val);
                        if (!val && lossSearch) {
                          setLossSearch('');
                          void refreshLossesOnly({ searchText: '' });
                        }
                      }}
                      onSearch={(val) => {
                        setLossSearch(val);
                        void refreshLossesOnly({ searchText: val });
                      }}
                    />
                    <Space size={6}>
                      <Switch
                        size="small"
                        checked={onlyUnsettled}
                        onChange={(checked) => {
                          setOnlyUnsettled(checked);
                          void refreshLossesOnly({ onlyUnsettledFlag: checked });
                        }}
                      />
                      <Text>仅看未结清</Text>
                    </Space>
                    <Tag color="red">
                      当月未结亏损合计：{formatPayrollYuan(pmLossesData?.total_ending_balance ?? '0.00')}
                    </Tag>
                  </Space>
                  {canManage ? (
                    <Space wrap>
                      <Button icon={<UploadOutlined />} onClick={openOpeningImportModal}>
                        导入期初亏损底表
                      </Button>
                      <Button
                        type="primary"
                        icon={<PlusOutlined />}
                        onClick={() => void openLossEntryModal(null)}
                      >
                        新增/维护月度亏损
                      </Button>
                    </Space>
                  ) : null}
                </div>

                <Table
                  rowKey="id"
                  size="small"
                  loading={loading}
                  columns={pmLossColumns}
                  dataSource={pmLossesData?.items ?? []}
                  scroll={{ x: 'max-content' }}
                  pagination={{ pageSize: 20, showTotal: (t) => `共 ${t} 条台账记录` }}
                />

                {(pmLossesData?.opening_batches?.length ?? 0) > 0 ? (
                  <Card size="small" title="期初亏损底表导入记录">
                    <Table
                      rowKey="id"
                      size="small"
                      pagination={false}
                      scroll={{ x: 'max-content' }}
                      dataSource={pmLossesData?.opening_batches ?? []}
                      columns={[
                        { title: '归属月', dataIndex: 'month', width: 95 },
                        { title: '来源文件', dataIndex: 'source_filename', width: 220 },
                        { title: '导入人数', dataIndex: 'row_count', width: 95 },
                        {
                          title: '期初合计',
                          dataIndex: 'total_opening_balance',
                          width: 130,
                          align: 'right',
                          render: formatPayrollYuan,
                        },
                        { title: '备注', dataIndex: 'note', render: (v) => v || '—' },
                        { title: '导入人', dataIndex: 'imported_by_name', width: 110 },
                        {
                          title: '导入时间',
                          dataIndex: 'created_at',
                          width: 155,
                          render: (v) => dayjs(v).format('YYYY-MM-DD HH:mm'),
                        },
                      ]}
                    />
                  </Card>
                ) : null}
              </div>
            ) : null}

            {activeTab === 'pool' ? (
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
                  title="正提成经理名单口径：仅纳入人员类别为「经理（PM）」且当月财务实得提成 > 0 的记录，按财务提成降序排列；严格剔除助理（PA）、质检以及仅领 Offer 保底的 0 提成经理，供人事核验及职能经理绩效均值核算使用。"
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
                    <Tag color="blue">正提成经理人数：{poolData?.total ?? 0} 人</Tag>
                    <Tag color="green">
                      有正提成经理合计基数：{formatPayrollYuan(poolData?.total_finance_commission ?? '0.00')}
                    </Tag>
                  </Space>
                  <Button
                    type="primary"
                    icon={<DownloadOutlined />}
                    loading={busyAction === 'export-pool'}
                    disabled={(poolData?.total ?? 0) === 0}
                    onClick={() => void handleExportPool()}
                  >
                    导出正提成经理名单
                  </Button>
                </div>
                <Table
                  rowKey="person_id"
                  size="small"
                  loading={loading}
                  columns={poolColumns}
                  dataSource={poolData?.items ?? []}
                  scroll={{ x: 'max-content' }}
                  pagination={{ pageSize: 20, showTotal: (t) => `共 ${t} 名有正提成经理` }}
                />
              </div>
            ) : null}
          </div>
        </div>
      </ScrollableListPage>

      {/* Finance commission preview-then-confirm modal */}
      <Modal
        title={`导入财务提成核算表（${month}）`}
        open={importModalOpen}
        width={880}
        onCancel={() => setImportModalOpen(false)}
        footer={[
          <Button key="cancel" onClick={() => setImportModalOpen(false)}>
            取消
          </Button>,
          <Button
            key="preview"
            loading={busyAction === 'preview-import'}
            disabled={!importFile || Boolean(busyAction)}
            onClick={() => void handlePreviewImport()}
          >
            第一步：上传预检
          </Button>,
          <Button
            key="confirm"
            type="primary"
            loading={busyAction === 'confirm-import'}
            disabled={!importPreview?.can_confirm || importPreview.month !== month || Boolean(busyAction)}
            onClick={() => void handleConfirmImport()}
          >
            第二步：确认入库
          </Button>,
        ]}
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            title="请上传财务《项目提成核算表》（优先读取「汇总」工作表，支持 .xlsx / .csv，大小不超过 10MB）。必填列：员工编号、姓名、人员类别（经理/助理/质检）、财务实得提成（不可为负数）；重复导入同月将自动生成新版本并替代旧批次。"
          />
          <Space wrap align="center">
            <Upload
              disabled={busyAction === 'confirm-import'}
              beforeUpload={(file) => {
                previewVersion.current++;
                setImportFile(file);
                setImportPreview(null);
                setImportError(null);
                return false;
              }}
              maxCount={1}
              accept=".xlsx,.csv"
              fileList={
                importFile
                  ? [{ uid: 'commission-file', name: importFile.name, status: 'done' }]
                  : []
              }
              onRemove={() => {
                previewVersion.current++;
                setImportFile(null);
                setImportPreview(null);
                setImportError(null);
              }}
            >
              <Button icon={<UploadOutlined />}>选择财务提成表文件</Button>
            </Upload>
            <Input
              placeholder="导入备注（选填，如：二次修正重导）"
              style={{ width: 280 }}
              value={importNote}
              onChange={(e) => setImportNote(e.target.value)}
            />
          </Space>

          {importError ? <Alert type="error" showIcon title={importError} /> : null}

          {importPreview ? (
            <Space orientation="vertical" size={10} style={{ width: '100%' }}>
              <Alert
                type={importPreview.can_confirm ? 'success' : 'error'}
                showIcon
                title={
                  importPreview.can_confirm
                    ? `预检通过（工作表：${importPreview.sheet_name}）：有效 ${importPreview.valid_rows} 条，提成合计 ${formatPayrollYuan(importPreview.total_commission)}，未结亏损提醒 ${importPreview.loss_alert_count} 条`
                    : `预检未通过：发现 ${importPreview.error_count} 处校验异常，整批已拦截，请修正表格后重新预检`
                }
              />
              {importPreview.errors.length > 0 ? (
                <Table
                  rowKey={(r, idx) => `${r.row_no}-${r.field}-${idx}`}
                  size="small"
                  columns={errorColumns}
                  dataSource={importPreview.errors}
                  pagination={{ pageSize: 6 }}
                />
              ) : (
                <Table
                  rowKey="row_no"
                  size="small"
                  dataSource={importPreview.preview_rows}
                  pagination={{ pageSize: 6 }}
                  columns={[
                    { title: '行号', dataIndex: 'row_no', width: 65 },
                    { title: '员工编号', dataIndex: 'employee_no', width: 120 },
                    { title: '姓名', dataIndex: 'person_name', width: 95 },
                    { title: '类别', dataIndex: 'person_category_label', width: 95 },
                    {
                      title: '财务提成',
                      dataIndex: 'finance_commission',
                      width: 110,
                      align: 'right',
                      render: formatPayrollYuan,
                    },
                    {
                      title: '亏损提醒',
                      key: 'alert',
                      width: 140,
                      render: (_, r) =>
                        r.has_unsettled_loss_alert ? (
                          <Tag color="red">待抵扣 {formatPayrollYuan(r.unsettled_loss_snapshot)}</Tag>
                        ) : (
                          '—'
                        ),
                    },
                    { title: '备注', dataIndex: 'remarks', render: (v) => v || '—' },
                  ]}
                />
              )}
            </Space>
          ) : null}
        </Space>
      </Modal>

      {/* Row remarks modal */}
      <Modal
        title={`维护调整/备注说明${remarksTarget ? ` · ${remarksTarget.personName}` : ''}`}
        open={Boolean(remarksTarget)}
        onCancel={() => setRemarksTarget(null)}
        confirmLoading={busyAction === 'save-remarks'}
        onOk={() => void handleSaveRemarks()}
      >
        <Form form={remarksForm} layout="vertical">
          <Form.Item label="手工调整或共同负责拆分说明" name="remarks">
            <Input.TextArea
              rows={3}
              maxLength={500}
              showCount
              placeholder="如：两位 PM 共同负责按 6:4 拆分，财务核算表已确认"
            />
          </Form.Item>
        </Form>
      </Modal>

      {/* Loss alert acknowledge modal */}
      <Modal
        title={`确认复核历史亏损提醒${ackTarget ? ` · ${ackTarget.personName}` : ''}`}
        open={Boolean(ackTarget)}
        onCancel={() => setAckTarget(null)}
        confirmLoading={busyAction === 'ack-loss'}
        onOk={() => void handleConfirmAck()}
      >
        <Space orientation="vertical" size={10} style={{ width: '100%' }}>
          <Alert
            type="warning"
            showIcon
            title={`该经理历史亏损台账尚有待抵扣余额 ${formatPayrollYuan(ackTarget?.unsettledBalance ?? '0.00')}。请确认财务线下核算表已核对过该笔亏损（确认复核不会改动提成金额）。`}
          />
          <Form form={ackForm} layout="vertical">
            <Form.Item label="复核备注" name="note">
              <Input.TextArea
                rows={3}
                maxLength={500}
                placeholder="例如：已与财务核对，本期提成表已按规则先行抵扣或经审批延后抵扣"
              />
            </Form.Item>
          </Form>
        </Space>
      </Modal>

      {/* PM loss opening import modal */}
      <Modal
        title={`导入 PM 历史亏损期初底表（${month}）`}
        open={openingModalOpen}
        width={760}
        onCancel={() => setOpeningModalOpen(false)}
        confirmLoading={busyAction === 'opening-import'}
        okText="开始校验并导入"
        onOk={() => void handleOpeningImport()}
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            title="支持 .xlsx / .csv（≤10MB）。必填列：员工编号、姓名、期初待抵扣亏损额（非负数，正数表示待抵扣亏损）；选填：依据说明。发现任意校验错误整批拦截不入库。"
          />
          <Space wrap align="center">
            <Upload
              beforeUpload={(file) => {
                setOpeningFile(file);
                setOpeningResult(null);
                setOpeningError(null);
                return false;
              }}
              maxCount={1}
              accept=".xlsx,.csv"
              fileList={
                openingFile
                  ? [{ uid: 'opening-file', name: openingFile.name, status: 'done' }]
                  : []
              }
              onRemove={() => {
                setOpeningFile(null);
                setOpeningResult(null);
                setOpeningError(null);
              }}
            >
              <Button icon={<UploadOutlined />}>选择期初亏损底表</Button>
            </Upload>
            <Input
              placeholder="导入批次说明（选填）"
              style={{ width: 260 }}
              value={openingNote}
              onChange={(e) => setOpeningNote(e.target.value)}
            />
          </Space>
          {openingError ? <Alert type="error" showIcon title={openingError} /> : null}
          {openingResult && openingResult.errors.length > 0 ? (
            <>
              <Alert
                type="error"
                showIcon
                title={`整批已拦截未入库：发现 ${openingResult.error_count} 处异常`}
              />
              <Table
                rowKey={(r, idx) => `${r.row_no}-${r.field}-${idx}`}
                size="small"
                columns={errorColumns}
                dataSource={openingResult.errors}
                pagination={{ pageSize: 6 }}
              />
            </>
          ) : null}
        </Space>
      </Modal>

      {/* PM loss manual save modal */}
      <Modal
        title={
          editingLoss
            ? `维护 PM 历史亏损（${editingLoss.person_name} · ${month}）`
            : `新增 PM 月度亏损记录（${month}）`
        }
        open={lossModalOpen}
        width={580}
        onCancel={() => {
          personSearchAbortRef.current?.abort();
          if (personSearchTimerRef.current !== null) {
            window.clearTimeout(personSearchTimerRef.current);
          }
          setLossModalOpen(false);
        }}
        confirmLoading={busyAction === 'save-loss'}
        okText="保存并同步结转"
        onOk={() => void handleSaveLossEntry()}
      >
        <Space orientation="vertical" size={10} style={{ width: '100%' }}>
          {lossFormError ? <Alert type="error" showIcon title={lossFormError} /> : null}
          <Form form={lossForm} layout="vertical">
            {editingLoss ? (
              <Form.Item label="项目经理">
                <Input
                  disabled
                  value={`${editingLoss.employee_no} · ${editingLoss.person_name}（版本 V${editingLoss.version}）`}
                />
              </Form.Item>
            ) : (
              <Form.Item
                label="选择项目经理"
                name="person_id"
                rules={[{ required: true, message: '请选择项目经理' }]}
              >
                <Select
                  showSearch
                  filterOption={false}
                  loading={personOptionsLoading}
                  placeholder="输入工号或姓名远程搜索"
                  onSearch={handlePersonOptionSearch}
                  onChange={handleLossPersonChange}
                  options={mergedPersonOptions.map((opt) => ({
                    value: opt.person_id,
                    label: `${opt.employee_no || '无工号'} · ${opt.person_name}${
                      Number(opt.previous_ending_balance) > 0
                        ? `（上期结余 ${formatPayrollYuan(opt.previous_ending_balance)}）`
                        : ''
                    }`,
                  }))}
                />
              </Form.Item>
            )}
            <Row gutter={12}>
              <Col span={8}>
                <Form.Item
                  label="期初待抵扣亏损（元）"
                  name="opening_balance"
                  tooltip="留空时自动沿用上月期末结余"
                >
                  <InputNumber
                    min={0}
                    max={9999999999.99}
                    precision={2}
                    style={{ width: '100%' }}
                    placeholder="自动带入上期"
                  />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item
                  label="本月新增亏损（元）"
                  name="new_loss_amount"
                  rules={[{ required: true, message: '请填写新增亏损' }]}
                >
                  <InputNumber min={0} max={9999999999.99} precision={2} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item
                  label="本月已抵扣（元）"
                  name="offset_amount"
                  rules={[{ required: true, message: '请填写抵扣金额' }]}
                >
                  <InputNumber min={0} max={9999999999.99} precision={2} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 12 }}
              title={`预计期末待抵扣结余：${formatPayrollYuan(computedEndingPreview)}（自动封底不小于 0，保存后同步更新后续月份期初结余）`}
            />
            <Form.Item
              label="依据说明"
              name="basis_note"
              rules={[
                { required: true, whitespace: true, message: '请填写亏损产生或抵扣的依据说明' },
              ]}
            >
              <Input.TextArea
                rows={3}
                maxLength={500}
                showCount
                placeholder="例如：XX项目验收扣款造成亏损，或财务2026-11提成表已核销抵扣2000元"
              />
            </Form.Item>
          </Form>
        </Space>
      </Modal>
    </>
  );
}
