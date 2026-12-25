import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Input,
  Modal,
  Radio,
  Select,
  Spin,
  Steps,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useMutation, useResource } from '../projects/useResource';
import {
  MAX_BATCH_PEOPLE,
  contractDispatchApi,
  parseSingleColumnPaste,
  type ContractBatchItemInput,
  type ContractBatchPreflightItem,
  type ContractBatchPreflightOut,
  type ContractDispatchBatchDetail,
  type ContractDispatchBatchItem,
  type ResolvedBatchPerson,
} from './contractDispatchApi';

export interface BatchDispatchSeedPerson {
  itemKey: string;
  personId?: number | null;
  onboardingId?: number | null;
  renewalId?: number | null;
  internRetentionDraftId?: number | null;
  partTimeExceptionRequestId?: number | null;
  replacesContractId?: number | null;
  companyId?: number | null;
  name: string;
  employeeNo?: string;
  scene?: string;
}

export interface ContractBatchDispatchModalProps {
  open: boolean;
  entrySource: 'ONBOARDING_LIST' | 'RENEWAL_LIST' | 'CONTRACT_MANAGEMENT';
  initialTemplateId?: number | null;
  initialPeople?: BatchDispatchSeedPerson[];
  onClose: () => void;
  onDispatched?: (batch: ContractDispatchBatchDetail) => void;
}

const ITEM_STATUS_META: Record<string, { label: string; color: string }> = {
  QUEUED: { label: '排队中', color: 'default' },
  RENDERING: { label: '渲染准备中', color: 'processing' },
  SENT_TO_FADADA: { label: '已发送签署', color: 'blue' },
  SIGNED: { label: '已签署归档', color: 'success' },
  FAILED: { label: '发送失败', color: 'error' },
  NEEDS_REVIEW: { label: '待核对', color: 'warning' },
  SKIPPED: { label: '已跳过', color: 'default' },
};

function makeIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `ctr-batch-${crypto.randomUUID()}`;
  }
  return `ctr-batch-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function ContractBatchDispatchModalBody({
  entrySource,
  initialTemplateId = null,
  initialPeople = [],
  onClose,
  onDispatched,
}: Omit<ContractBatchDispatchModalProps, 'open'>) {
  const [step, setStep] = useState(0);

  // Step 1: template selection (uses hr.dispatch_contracts read-only published options endpoint)
  const loadTemplates = useCallback(
    (signal: AbortSignal) => contractDispatchApi.listTemplateOptions(signal),
    [],
  );
  const templatesState = useResource(loadTemplates, { refreshOnPermissionsChanged: true });
  const templates = useMemo(
    () => (templatesState.data?.items ?? []).filter(t => t.allow_manual_select !== false),
    [templatesState.data?.items],
  );
  const templatesLoading = templatesState.loading;
  const [selectionMode, setSelectionMode] = useState<'RULE_MATCHED' | 'UNIFIED_TEMPLATE'>(
    initialTemplateId ? 'UNIFIED_TEMPLATE' : 'RULE_MATCHED',
  );
  const [defaultTemplateId, setDefaultTemplateId] = useState<number | null>(
    initialTemplateId ?? null,
  );

  // Step 2: people selection (with real server-side pagination & cross-page selection)
  const [selectedPeople, setSelectedPeople] = useState<BatchDispatchSeedPerson[]>(initialPeople);
  const [searchQuery, setSearchQuery] = useState('');
  const [submittedQuery, setSubmittedQuery] = useState('');
  const [searchPage, setSearchPage] = useState(1);
  const [searchPageSize, setSearchPageSize] = useState(20);
  const loadSearchPeople = useCallback(
    (signal: AbortSignal) =>
      entrySource === 'CONTRACT_MANAGEMENT'
        ? contractDispatchApi.resolvePeople(
            {
              query: submittedQuery,
              page: searchPage,
              page_size: searchPageSize,
              limit: searchPageSize,
            },
            signal,
          )
        : Promise.resolve({
            matched: [],
            ambiguous: [],
            unmatched: [],
            duplicate_count: 0,
            total: 0,
            page: 1,
            page_size: 20,
          }),
    [entrySource, submittedQuery, searchPage, searchPageSize],
  );
  const searchState = useResource(loadSearchPeople, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });
  const searchResults = searchState.data?.matched ?? [];
  const searchTotal = searchState.data?.total ?? searchResults.length;
  const searchLoading = searchState.loading;
  const [pasteListOpen, setPasteListOpen] = useState(false);
  const [pasteListText, setPasteListText] = useState('');
  const [pasteListResult, setPasteListResult] = useState<{
    matched: ResolvedBatchPerson[];
    ambiguous: { token: string; candidates: ResolvedBatchPerson[] }[];
    unmatched: string[];
    duplicateCount: number;
  } | null>(null);
  const [disambiguateChoices, setDisambiguateChoices] = useState<Record<string, number>>({});
  const resolvePeopleMut = useMutation();

  // Step 3: preflight & per-row overrides
  const [overridesByKey, setOverridesByKey] = useState<Record<string, Record<string, string>>>({});
  const [overridesDirty, setOverridesDirty] = useState(false);
  const [templateOverrideByKey, setTemplateOverrideByKey] = useState<
    Record<string, { templateId: number; reason: string }>
  >({});
  const [onlyEditable, setOnlyEditable] = useState(true);
  const [skipBlocked, setSkipBlocked] = useState(false);
  const [checkedRowKeys, setCheckedRowKeys] = useState<string[]>([]);
  const [preflight, setPreflight] = useState<ContractBatchPreflightOut | null>(null);
  const preflightAbortRef = useRef<AbortController | null>(null);
  const preflightReqIdRef = useRef(0);
  const [preflightPending, setPreflightPending] = useState(false);
  const [preflightError, setPreflightError] = useState<Error | null>(null);
  const [preflightSnapshot, setPreflightSnapshot] = useState<string>('');

  // Bulk same-value modal
  const [bulkSameOpen, setBulkSameOpen] = useState(false);
  const [bulkSameField, setBulkSameField] = useState<string>('');
  const [bulkSameValue, setBulkSameValue] = useState<string>('');
  const [bulkSameOnlyBlank, setBulkSameOnlyBlank] = useState(true);

  // Bulk Excel single-column paste modal
  const [bulkPasteOpen, setBulkPasteOpen] = useState(false);
  const [bulkPasteField, setBulkPasteField] = useState<string>('');
  const [bulkPasteText, setBulkPasteText] = useState('');

  // Row template switch modal
  const [switchRowKey, setSwitchRowKey] = useState<string | null>(null);
  const [switchTemplateId, setSwitchTemplateId] = useState<number | null>(null);
  const [switchReason, setSwitchReason] = useState('');

  // Step 4: sample PDF preview (AbortController + monotonic reqId avoids useMutation drop deadlock)
  const previewReqIdRef = useRef(0);
  const previewAbortRef = useRef<AbortController | null>(null);
  const [sampleItemKey, setSampleItemKey] = useState<string>('');
  const [previewBlobUrl, setPreviewBlobUrl] = useState<string | null>(null);
  const [previewPages, setPreviewPages] = useState<number>(0);
  const [previewFingerprint, setPreviewFingerprint] = useState<string>('');
  const [previewSamplePersonId, setPreviewSamplePersonId] = useState<number | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<Error | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState<string>(makeIdempotencyKey);
  const dispatchMut = useMutation();

  // Step 5: result
  const [batchResult, setBatchResult] = useState<ContractDispatchBatchDetail | null>(null);
  const [copyingContractId, setCopyingContractId] = useState<number | null>(null);
  const [retryingItemId, setRetryingItemId] = useState<number | null>(null);
  const refreshBatchMut = useMutation();
  const signingUrlMut = useMutation();
  const retryItemMut = useMutation();

  const clearPreviewBlob = useCallback(() => {
    previewAbortRef.current?.abort();
    previewAbortRef.current = null;
    setPreviewLoading(false);
    setPreviewError(null);
    setPreviewBlobUrl(prev => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
    setPreviewFingerprint('');
    setPreviewPages(0);
  }, []);

  useEffect(() => {
    return () => {
      preflightReqIdRef.current += 1;
      preflightAbortRef.current?.abort();
      previewReqIdRef.current += 1;
      previewAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    return () => {
      if (previewBlobUrl) URL.revokeObjectURL(previewBlobUrl);
    };
  }, [previewBlobUrl]);

  const buildItemsPayload = useCallback(
    (
      nextOverrides = overridesByKey,
      nextTplOverrides = templateOverrideByKey,
    ): ContractBatchItemInput[] =>
      selectedPeople.map(p => {
        const tplOv = nextTplOverrides[p.itemKey];
        return {
          item_key: p.itemKey,
          person_id: p.personId ?? null,
          onboarding_id: p.onboardingId ?? null,
          renewal_id: p.renewalId ?? null,
          intern_retention_draft_id: p.internRetentionDraftId ?? null,
          part_time_exception_request_id: p.partTimeExceptionRequestId ?? null,
          replaces_contract_id: p.replacesContractId ?? null,
          company_id: p.companyId ?? null,
          scene: p.scene ?? null,
          template_id: tplOv?.templateId ?? null,
          template_switch_reason: tplOv?.reason ?? '',
          field_overrides: nextOverrides[p.itemKey] ?? {},
          skip: false,
          skip_reason: '',
        };
      }),
    [selectedPeople, overridesByKey, templateOverrideByKey],
  );

  const runPreflight = useCallback(
    async (
      nextOverrides = overridesByKey,
      nextTplOverrides = templateOverrideByKey,
      onDone?: (res: ContractBatchPreflightOut) => void,
    ) => {
      preflightAbortRef.current?.abort();
      const controller = new AbortController();
      preflightAbortRef.current = controller;
      const reqId = ++preflightReqIdRef.current;
      const snapshot = JSON.stringify({
        overrides: nextOverrides,
        templates: nextTplOverrides,
      });
      clearPreviewBlob();
      setIdempotencyKey(makeIdempotencyKey());
      setPreflightError(null);
      setPreflightPending(true);
      try {
        const res = await contractDispatchApi.preflight(
          {
            entry_source: entrySource,
            selection_mode: selectionMode,
            default_template_id: selectionMode === 'UNIFIED_TEMPLATE' ? defaultTemplateId : null,
            items: buildItemsPayload(nextOverrides, nextTplOverrides),
          },
          controller.signal,
        );
        if (preflightReqIdRef.current !== reqId || controller.signal.aborted) return;
        setPreflight(res);
        setPreflightSnapshot(snapshot);
        setOverridesDirty(false);
        setPreflightPending(false);
        onDone?.(res);
      } catch (err) {
        if (controller.signal.aborted || preflightReqIdRef.current !== reqId) return;
        setPreflightError(err instanceof Error ? err : new Error('预检核对失败，请稍后重试'));
        setPreflightPending(false);
      }
    },
    [
      entrySource,
      selectionMode,
      defaultTemplateId,
      buildItemsPayload,
      overridesByKey,
      templateOverrideByKey,
      clearPreviewBlob,
    ],
  );

  const runSamplePreview = useCallback(
    async (
      targetItemKey?: string,
      nextOverrides = overridesByKey,
      nextTplOverrides = templateOverrideByKey,
    ) => {
      previewAbortRef.current?.abort();
      const controller = new AbortController();
      previewAbortRef.current = controller;
      const reqId = ++previewReqIdRef.current;

      setPreviewBlobUrl(prev => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
      setPreviewFingerprint('');
      setPreviewPages(0);
      setPreviewError(null);
      setPreviewLoading(true);

      try {
        const res = await contractDispatchApi.previewPdf(
          {
            entry_source: entrySource,
            selection_mode: selectionMode,
            default_template_id: selectionMode === 'UNIFIED_TEMPLATE' ? defaultTemplateId : null,
            items: buildItemsPayload(nextOverrides, nextTplOverrides),
            sample_item_key: targetItemKey || undefined,
            skip_blocked: skipBlocked,
          },
          controller.signal,
        );
        const url = URL.createObjectURL(res.blob);
        if (previewReqIdRef.current !== reqId || controller.signal.aborted) {
          URL.revokeObjectURL(url);
          return;
        }
        setPreviewBlobUrl(url);
        setPreviewPages(res.pages);
        setPreviewFingerprint(res.fingerprint);
        setPreviewSamplePersonId(res.samplePersonId);
        setSampleItemKey(res.sampleItemKey);
        setPreviewLoading(false);
      } catch (err) {
        if (controller.signal.aborted || previewReqIdRef.current !== reqId) {
          return;
        }
        setPreviewError(err instanceof Error ? err : new Error('样例 PDF 渲染失败'));
        setPreviewLoading(false);
      }
    },
    [
      entrySource,
      selectionMode,
      defaultTemplateId,
      buildItemsPayload,
      overridesByKey,
      templateOverrideByKey,
      skipBlocked,
    ],
  );

  function handleSearchPeople(query: string) {
    setSearchQuery(query);
    setSubmittedQuery(query);
    setSearchPage(1);
  }

  function updateSelectedPeople(nextPeople: BatchDispatchSeedPerson[]) {
    setSelectedPeople(nextPeople);
    const validKeys = new Set(nextPeople.map(p => p.itemKey));
    setCheckedRowKeys(prev => prev.filter(k => validKeys.has(k)));
  }

  function addResolvedPeople(people: ResolvedBatchPerson[]) {
    setSelectedPeople(prev => {
      const existingPersonIds = new Set(prev.map(p => p.personId).filter(Boolean));
      const next = [...prev];
      for (const p of people) {
        if (existingPersonIds.has(p.person_id)) continue;
        existingPersonIds.add(p.person_id);
        next.push({
          itemKey: `person-${p.person_id}`,
          personId: p.person_id,
          companyId: p.company_id ?? null,
          name: p.name,
          employeeNo: p.employee_no,
        });
      }
      return next;
    });
  }

  async function handleResolvePasteList() {
    const lines = pasteListText
      .replace(/\r\n/g, '\n')
      .split('\n')
      .map(s => s.trim())
      .filter(Boolean);
    if (!lines.length) {
      message.warning('请粘贴至少一行姓名或员工编号');
      return;
    }
    await resolvePeopleMut.run(
      () => contractDispatchApi.resolvePeople({ query: '', page: 1, limit: 200, raw_lines: lines }),
      res => {
        setPasteListResult({
          matched: res.matched ?? [],
          ambiguous: (res.ambiguous ?? []).map(a => ({
            token: a.token,
            candidates: a.candidates ?? [],
          })),
          unmatched: res.unmatched ?? [],
          duplicateCount: res.duplicate_count ?? 0,
        });
        setDisambiguateChoices({});
      },
    );
  }

  function handleApplyPasteList() {
    if (!pasteListResult) return;
    const toAdd: ResolvedBatchPerson[] = [...pasteListResult.matched];
    const unresolvedTokens: string[] = [];
    for (const amb of pasteListResult.ambiguous) {
      const chosenId = disambiguateChoices[amb.token];
      const chosen = amb.candidates.find(c => c.person_id === chosenId);
      if (chosen) {
        toAdd.push(chosen);
      } else {
        unresolvedTokens.push(amb.token);
      }
    }
    if (unresolvedTokens.length > 0 && toAdd.length === 0) {
      message.warning(`请先为同名人员完成消歧选择：${unresolvedTokens.join('、')}`);
      return;
    }
    addResolvedPeople(toAdd);
    setPasteListOpen(false);
    setPasteListText('');
    setPasteListResult(null);
    if (unresolvedTokens.length > 0) {
      message.warning(
        `已加入 ${toAdd.length} 人；以下同名记录未选择消歧员工已跳过：${unresolvedTokens.join('、')}`,
      );
    } else {
      message.success(`已加入 ${toAdd.length} 名待发合同人员`);
    }
  }

  // Step 3 cell edit & restore
  function updateCellOverride(itemKey: string, varName: string, value: string) {
    const nextOverrides = {
      ...overridesByKey,
      [itemKey]: { ...(overridesByKey[itemKey] ?? {}), [varName]: value },
    };
    setOverridesByKey(nextOverrides);
    setOverridesDirty(true);
    clearPreviewBlob();
  }

  function restoreCellOverride(itemKey: string, varName: string) {
    const current = { ...(overridesByKey[itemKey] ?? {}) };
    delete current[varName];
    const next = { ...overridesByKey, [itemKey]: current };
    setOverridesByKey(next);
    void runPreflight(next, templateOverrideByKey);
  }

  const getLiveCellValue = useCallback(
    (row: ContractBatchPreflightItem, varName: string): string => {
      const localOverride = overridesByKey[row.item_key]?.[varName];
      if (localOverride !== undefined) return localOverride;
      const meta = (row.field_metas ?? []).find(m => m.var === varName);
      if (meta) return meta.resolved_value;
      return (row.resolved_fields ?? {})[varName] ?? '';
    },
    [overridesByKey],
  );

  // Editable variables from preflight
  const allVariables = useMemo(
    () => preflight?.all_variables ?? [],
    [preflight?.all_variables],
  );
  const editableVariables = useMemo(
    () => preflight?.editable_variables ?? [],
    [preflight?.editable_variables],
  );
  const readonlySet = useMemo(
    () => new Set(preflight?.readonly_variables ?? []),
    [preflight?.readonly_variables],
  );
  const personalUniqueSet = useMemo(
    () => new Set(preflight?.personal_unique_variables ?? []),
    [preflight?.personal_unique_variables],
  );

  const missingVariables = useMemo(() => {
    const rows = preflight?.items ?? [];
    const missing = new Set<string>();
    for (const row of rows) {
      for (const meta of row.field_metas ?? []) {
        if (meta.required && meta.missing) missing.add(meta.var);
      }
    }
    return editableVariables.filter(v => missing.has(v));
  }, [preflight?.items, editableVariables]);

  const visibleVariables = useMemo(
    () =>
      onlyEditable
        ? missingVariables.length > 0
          ? missingVariables
          : editableVariables
        : allVariables,
    [onlyEditable, missingVariables, editableVariables, allVariables],
  );

  // Target rows for bulk fill (checked rows, or all rows if none checked for Excel paste)
  const bulkSameTargets = useMemo(() => {
    const items = preflight?.items ?? [];
    if (!checkedRowKeys.length) return [];
    const keySet = new Set(checkedRowKeys);
    return items.filter(it => keySet.has(it.item_key));
  }, [preflight?.items, checkedRowKeys]);

  const bulkSameEffectiveCount = useMemo(() => {
    if (!bulkSameField) return 0;
    return bulkSameTargets.filter(row => {
      const meta = (row.field_metas ?? []).find(m => m.var === bulkSameField);
      if (!meta || meta.readonly) return false;
      if (bulkSameOnlyBlank) return !getLiveCellValue(row, bulkSameField).trim();
      return true;
    }).length;
  }, [bulkSameTargets, bulkSameField, bulkSameOnlyBlank, getLiveCellValue]);

  function handleApplyBulkSame() {
    if (!bulkSameField) {
      message.warning('请选择要填充的字段');
      return;
    }
    if (personalUniqueSet.has(bulkSameField)) {
      message.error(`「${bulkSameField}」属于个人唯一字段，禁止多人同值填充`);
      return;
    }
    const nextOverrides = { ...overridesByKey };
    let filled = 0;
    for (const row of bulkSameTargets) {
      const meta = (row.field_metas ?? []).find(m => m.var === bulkSameField);
      if (!meta || meta.readonly) continue;
      if (bulkSameOnlyBlank && getLiveCellValue(row, bulkSameField).trim()) continue;
      nextOverrides[row.item_key] = {
        ...(nextOverrides[row.item_key] ?? {}),
        [bulkSameField]: bulkSameValue,
      };
      filled += 1;
    }
    setOverridesByKey(nextOverrides);
    setBulkSameOpen(false);
    message.success(`已为 ${filled} 人填充「${bulkSameField}」`);
    void runPreflight(nextOverrides, templateOverrideByKey);
  }

  const bulkPasteTargets = useMemo(() => {
    const items = preflight?.items ?? [];
    if (checkedRowKeys.length) {
      const keySet = new Set(checkedRowKeys);
      return items.filter(it => keySet.has(it.item_key));
    }
    return items;
  }, [preflight?.items, checkedRowKeys]);

  const bulkPasteParsed = useMemo(() => {
    if (!bulkPasteText) return null;
    return parseSingleColumnPaste(bulkPasteText, bulkPasteTargets.length);
  }, [bulkPasteText, bulkPasteTargets.length]);

  function handleApplyBulkPaste() {
    if (!bulkPasteField) {
      message.warning('请选择目标字段');
      return;
    }
    const parsed = parseSingleColumnPaste(bulkPasteText, bulkPasteTargets.length);
    if (!parsed.ok) {
      message.error(parsed.error);
      return;
    }
    const nextOverrides = { ...overridesByKey };
    let changed = 0;
    bulkPasteTargets.forEach((row, idx) => {
      const val = parsed.values[idx];
      // Middle blank line preserves original value without shifting subsequent rows
      if (!val) return;
      const meta = (row.field_metas ?? []).find(m => m.var === bulkPasteField);
      if (meta?.readonly) return;
      nextOverrides[row.item_key] = {
        ...(nextOverrides[row.item_key] ?? {}),
        [bulkPasteField]: val,
      };
      changed += 1;
    });
    setOverridesByKey(nextOverrides);
    setBulkPasteOpen(false);
    setBulkPasteText('');
    message.success(`已按行更新 ${changed} 人的「${bulkPasteField}」（空行已保留原值）`);
    void runPreflight(nextOverrides, templateOverrideByKey);
  }

  function handleSaveRowTemplateSwitch() {
    if (!switchRowKey || !switchTemplateId) return;
    if (!switchReason.trim()) {
      message.error('切换非规则推荐模板必须填写切换原因');
      return;
    }
    const nextTplOverrides = {
      ...templateOverrideByKey,
      [switchRowKey]: { templateId: switchTemplateId, reason: switchReason.trim() },
    };
    setTemplateOverrideByKey(nextTplOverrides);
    setSwitchRowKey(null);
    void runPreflight(overridesByKey, nextTplOverrides);
  }

  const sendableItems = useMemo(
    () => (preflight?.items ?? []).filter(r => !r.skip && !r.blocked),
    [preflight?.items],
  );
  const skippedOrBlockedItems = useMemo(
    () => (preflight?.items ?? []).filter(r => r.skip || r.blocked),
    [preflight?.items],
  );

  const currentPreflightSnapshot = JSON.stringify({
    overrides: overridesByKey,
    templates: templateOverrideByKey,
  });
  const preflightMatchesCurrentInput =
    Boolean(preflight) && !overridesDirty && preflightSnapshot === currentPreflightSnapshot;

  async function handleConfirmDispatch() {
    if (!previewFingerprint) {
      message.error('请先预览合同 PDF 效果后再确认发送');
      return;
    }
    await dispatchMut.run(
      () =>
        contractDispatchApi.dispatch({
          idempotency_key: idempotencyKey,
          preview_fingerprint: previewFingerprint,
          entry_source: entrySource,
          selection_mode: selectionMode,
          default_template_id: selectionMode === 'UNIFIED_TEMPLATE' ? defaultTemplateId : null,
          sample_person_id: previewSamplePersonId,
          skip_blocked: skipBlocked,
          items: buildItemsPayload(),
        }),
      batch => {
        setBatchResult(batch);
        setStep(4);
        message.success(`批次 #${batch.id} 已提交，${batch.queued_count} 份合同正在后台异步发单`);
        onDispatched?.(batch);
      },
    );
  }

  async function handleRefreshResult() {
    if (!batchResult) return;
    await refreshBatchMut.run(
      () => contractDispatchApi.getBatchDetail(batchResult.id),
      latest => setBatchResult(latest),
    );
  }

  async function handleCopySigningUrl(contractId: number) {
    setCopyingContractId(contractId);
    try {
      await signingUrlMut.run(
        () => contractDispatchApi.getSigningUrl(contractId),
        async res => {
          try {
            await navigator.clipboard.writeText(res.signing_url);
            message.success('已复制员工 H5 催签链接');
          } catch {
            message.info(`催签链接：${res.signing_url}`);
          }
        },
      );
    } finally {
      setCopyingContractId(null);
    }
  }

  async function handleRetryBatchItem(itemId: number) {
    if (!batchResult) return;
    setRetryingItemId(itemId);
    try {
      await retryItemMut.run(
        () => contractDispatchApi.retryBatchItem(batchResult.id, itemId),
        async () => {
          message.success('已重新提交发送，正在刷新进度');
          await handleRefreshResult();
        },
      );
    } finally {
      setRetryingItemId(prev => (prev === itemId ? null : prev));
    }
  }

  // Dynamic columns for Step 3 table
  const step3Columns = useMemo<ColumnsType<ContractBatchPreflightItem>>(() => {
    const base: ColumnsType<ContractBatchPreflightItem> = [
      {
        title: '姓名',
        dataIndex: 'person_name',
        width: 100,
        fixed: 'left',
        render: (v: string, row) => (
          <div>
            <div>{v || '—'}</div>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {row.employee_no || '无工号'}
            </Typography.Text>
          </div>
        ),
      },
      {
        title: '校验状态',
        width: 170,
        render: (_, row) => {
          if (row.skip) return <Tag>人工跳过</Tag>;
          if (row.blocked) {
            return (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <Tag color="error">暂不可发送</Tag>
                <Typography.Text type="danger" style={{ fontSize: 12 }}>
                  {(row.blockers ?? []).join('；')}
                </Typography.Text>
              </div>
            );
          }
          return <Tag color="success">可发送</Tag>;
        },
      },
      {
        title: '签约主体',
        dataIndex: 'company_name',
        width: 170,
        render: (v: string) => v || '—',
      },
      {
        title: '匹配模板',
        width: 180,
        render: (_, row) => (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            <span>
              {row.template_name
                ? `${row.template_name} (v${row.template_version_no ?? 1})`
                : '未匹配'}
            </span>
            {selectionMode === 'RULE_MATCHED' && (
              <Button
                type="link"
                size="small"
                style={{ padding: 0, height: 'auto', textAlign: 'left' }}
                onClick={() => {
                  setSwitchRowKey(row.item_key);
                  setSwitchTemplateId(row.template_id ?? null);
                  setSwitchReason(row.template_switch_reason || '');
                }}
              >
                切换模板
              </Button>
            )}
          </div>
        ),
      },
    ];

    const varCols: ColumnsType<ContractBatchPreflightItem> = visibleVariables.map(varName => ({
      title: (
        <span>
          {varName}
          {readonlySet.has(varName) && (
            <Tag style={{ marginInlineStart: 4, fontSize: 11 }}>只读</Tag>
          )}
        </span>
      ),
      key: `var-${varName}`,
      width: 190,
      render: (_, row) => {
        const meta = (row.field_metas ?? []).find(m => m.var === varName);
        if (!meta) return <Typography.Text type="secondary">—</Typography.Text>;
        const localOverride = overridesByKey[row.item_key]?.[varName];
        const currentVal = localOverride !== undefined ? localOverride : meta.resolved_value;
        if (meta.readonly) {
          return (
            <Typography.Text
              data-testid={`readonly-${row.item_key}-${varName}`}
              type={meta.missing ? 'danger' : undefined}
            >
              {meta.resolved_value || '—'}
            </Typography.Text>
          );
        }
        const isChanged =
          localOverride !== undefined && localOverride !== meta.system_value;
        return (
          <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
            <Input
              size="small"
              aria-label={`${row.person_name}-${varName}`}
              status={meta.missing && !currentVal.trim() ? 'error' : undefined}
              value={currentVal}
              placeholder={meta.required ? '必填' : '选填'}
              onChange={e => updateCellOverride(row.item_key, varName, e.target.value)}
            />
            {(meta.overridden || isChanged) && (
              <Button
                type="link"
                size="small"
                style={{ padding: '0 2px', flexShrink: 0 }}
                onClick={() => restoreCellOverride(row.item_key, varName)}
              >
                还原
              </Button>
            )}
          </div>
        );
      },
    }));

    return [...base, ...varCols];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visibleVariables, readonlySet, overridesByKey, selectionMode, templateOverrideByKey]);

  const overCap = selectedPeople.length > MAX_BATCH_PEOPLE;

  return (
    <Modal
      open
      title="批量发送电子合同"
      width={1180}
      styles={{ body: { maxHeight: 'calc(100vh - 220px)', overflowY: 'auto' } }}
      footer={null}
      onCancel={() => {
        if (!dispatchMut.pending) onClose();
      }}
      destroyOnHidden
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16, width: '100%', minWidth: 0 }}>
        <Steps
          size="small"
          current={step}
          items={[
            { title: '选择模板' },
            { title: '选择人员' },
            { title: '核对与补填' },
            { title: '预览合同效果' },
            { title: '发送结果' },
          ]}
        />

        {/* Step 1: Template selection */}
        {step === 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {templatesState.error && (
              <Alert type="error" showIcon title={templatesState.error.message} />
            )}
            <Radio.Group
              value={selectionMode}
              onChange={e => setSelectionMode(e.target.value)}
              options={[
                { value: 'RULE_MATCHED', label: '按规则自动匹配模板（推荐）' },
                { value: 'UNIFIED_TEMPLATE', label: '手动指定同一份合同模板' },
              ]}
            />
            {selectionMode === 'UNIFIED_TEMPLATE' && (
              <Select
                aria-label="选择统一合同模板"
                loading={templatesLoading}
                placeholder="请选择已发布的合同模板"
                style={{ maxWidth: 460 }}
                value={defaultTemplateId ?? undefined}
                onChange={val => setDefaultTemplateId(val)}
                options={templates.map(t => ({
                  value: t.id,
                  label: `${t.name}（${t.contract_type} / v${t.current_version_no ?? 1}）`,
                }))}
              />
            )}
            <Alert
              type="info"
              showIcon
              title="发送说明"
              description="仅使用已发布的正式合同模板，并按员工对应公司自动盖章；如未匹配到模板或公司未开通自动盖章，系统将直接提示拦截，不会误用其他模板或错误公章。"
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <Button onClick={onClose}>取消</Button>
              <Button
                type="primary"
                disabled={selectionMode === 'UNIFIED_TEMPLATE' && !defaultTemplateId}
                onClick={() => setStep(1)}
              >
                下一步：选择人员
              </Button>
            </div>
          </div>
        )}

        {/* Step 2: Select / verify people */}
        {step === 1 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: 8,
                alignItems: 'center',
                justifyContent: 'space-between',
              }}
            >
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                {entrySource === 'CONTRACT_MANAGEMENT' && (
                  <>
                    <Input.Search
                      aria-label="搜索员工姓名或工号"
                      placeholder="输入姓名或员工编号搜索"
                      style={{ width: 260 }}
                      value={searchQuery}
                      onChange={e => setSearchQuery(e.target.value)}
                      onSearch={val => void handleSearchPeople(val)}
                      loading={searchLoading}
                    />
                    <Button
                      onClick={() => {
                        setPasteListText('');
                        setPasteListResult(null);
                        setPasteListOpen(true);
                      }}
                    >
                      粘贴名单批量加入
                    </Button>
                  </>
                )}
                <Typography.Text strong>
                  当前已选 {selectedPeople.length} 人（单批上限 {MAX_BATCH_PEOPLE} 人）
                </Typography.Text>
              </div>
              {selectedPeople.length > 0 && (
                <Button size="small" onClick={() => updateSelectedPeople([])}>
                  清空已选
                </Button>
              )}
            </div>

            {searchState.error && (
              <Alert type="error" showIcon title={searchState.error.message} />
            )}

            {preflightError && (
              <Alert type="error" showIcon title={preflightError.message} />
            )}

            {overCap && (
              <Alert
                type="error"
                showIcon
                title={`单批最多 ${MAX_BATCH_PEOPLE} 人`}
                description={`当前已选 ${selectedPeople.length} 人，超过单批 ${MAX_BATCH_PEOPLE} 人上限，请先删减人员后再进入下一步。`}
              />
            )}

            {entrySource === 'CONTRACT_MANAGEMENT' && (
              <Table<ResolvedBatchPerson>
                bordered
                size="small"
                rowKey="person_id"
                loading={searchLoading}
                dataSource={searchResults}
                scroll={{ x: 'max-content', y: 200 }}
                pagination={{
                  current: searchPage,
                  pageSize: searchPageSize,
                  total: searchTotal,
                  showSizeChanger: true,
                  pageSizeOptions: ['10', '20', '50'],
                  showTotal: t => `共 ${t} 人`,
                  onChange: (nextPage, nextSize) => {
                    setSearchPage(nextSize !== searchPageSize ? 1 : nextPage);
                    setSearchPageSize(nextSize);
                  },
                }}
                rowSelection={{
                  preserveSelectedRowKeys: true,
                  selectedRowKeys: selectedPeople
                    .map(p => p.personId)
                    .filter((id): id is number => typeof id === 'number'),
                  onChange: keys => {
                    const nextKeySet = new Set(
                      keys.map(Number).filter(id => Number.isFinite(id)),
                    );
                    const visibleIds = new Set(searchResults.map(r => r.person_id));
                    const existingByPersonId = new Map<number, BatchDispatchSeedPerson>();
                    for (const p of selectedPeople) {
                      if (typeof p.personId === 'number') {
                        existingByPersonId.set(p.personId, p);
                      }
                    }
                    const keepOther = selectedPeople.filter(
                      p =>
                        !p.personId ||
                        (!visibleIds.has(p.personId) && nextKeySet.has(p.personId)),
                    );
                    const addedOnPage = searchResults
                      .filter(r => nextKeySet.has(r.person_id))
                      .map(r => {
                        const existing = existingByPersonId.get(r.person_id);
                        if (existing) {
                          return {
                            ...existing,
                            companyId: existing.companyId ?? r.company_id ?? null,
                            name: existing.name || r.name,
                            employeeNo: existing.employeeNo || r.employee_no,
                          };
                        }
                        return {
                          itemKey: `person-${r.person_id}`,
                          personId: r.person_id,
                          companyId: r.company_id ?? null,
                          name: r.name,
                          employeeNo: r.employee_no,
                        };
                      });
                    updateSelectedPeople([...keepOther, ...addedOnPage]);
                  },
                }}
                columns={[
                  { title: '姓名', dataIndex: 'name', width: 110 },
                  { title: '员工编号', dataIndex: 'employee_no', width: 130, render: v => v || '—' },
                  { title: '所属公司', dataIndex: 'company_name', width: 180, render: v => v || '—' },
                  { title: '部门', dataIndex: 'department_name', width: 150, render: v => v || '—' },
                  { title: '岗位', dataIndex: 'position_name', width: 150, render: v => v || '—' },
                ]}
              />
            )}

            <div>
              <Typography.Text type="secondary" style={{ display: 'block', marginBottom: 6 }}>
                待发送人员名单（{selectedPeople.length} 人）：
              </Typography.Text>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, maxHeight: 140, overflowY: 'auto' }}>
                {selectedPeople.map(p => (
                  <Tag
                    key={p.itemKey}
                    closable
                    onClose={() =>
                      updateSelectedPeople(selectedPeople.filter(item => item.itemKey !== p.itemKey))
                    }
                  >
                    {p.name}
                    {p.employeeNo ? ` (${p.employeeNo})` : ''}
                  </Tag>
                ))}
                {!selectedPeople.length && (
                  <Typography.Text type="secondary">暂未选择人员</Typography.Text>
                )}
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <Button onClick={() => setStep(0)}>上一步</Button>
              <Button
                type="primary"
                disabled={selectedPeople.length === 0 || overCap}
                loading={preflightPending}
                onClick={() => {
                  void runPreflight(overridesByKey, templateOverrideByKey, () => setStep(2));
                }}
              >
                下一步：核对人员信息
              </Button>
            </div>
          </div>
        )}

        {/* Step 3: Per-person review & batch fill */}
        {step === 2 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
            {preflightError && (
              <Alert type="error" showIcon title={preflightError.message} />
            )}

            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: 8,
                alignItems: 'center',
                justifyContent: 'space-between',
              }}
            >
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                <Switch
                  checked={onlyEditable}
                  onChange={setOnlyEditable}
                  checkedChildren="仅看需补填"
                  unCheckedChildren="全部字段"
                />
                <Button
                  disabled={checkedRowKeys.length === 0 || editableVariables.length === 0}
                  onClick={() => {
                    const defaultField =
                      editableVariables.find(v => !personalUniqueSet.has(v)) ?? '';
                    setBulkSameField(defaultField);
                    setBulkSameValue('');
                    setBulkSameOnlyBlank(true);
                    setBulkSameOpen(true);
                  }}
                >
                  批量填相同内容（已选 {checkedRowKeys.length} 人）
                </Button>
                <Button
                  disabled={editableVariables.length === 0}
                  onClick={() => {
                    setBulkPasteField(editableVariables[0] ?? '');
                    setBulkPasteText('');
                    setBulkPasteOpen(true);
                  }}
                >
                  Excel 单列粘贴（填不同内容）
                </Button>
                <Button
                  loading={preflightPending}
                  onClick={() => void runPreflight()}
                >
                  重新核对
                </Button>
              </div>
              {preflight && (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <Tag color={preflightMatchesCurrentInput ? 'success' : 'warning'}>
                    {preflightMatchesCurrentInput ? '核对结果已更新' : '输入已变更，请重新核对'}
                  </Tag>
                  <Tag color="success">可发送 {preflight.sendable_count} 人</Tag>
                  <Tag color={preflight.blocked_count > 0 ? 'error' : 'default'}>
                    异常 {preflight.blocked_count} 人
                  </Tag>
                  <Tag>跳过 {preflight.skipped_count} 人</Tag>
                </div>
              )}
            </div>

            <Table<ContractBatchPreflightItem>
              bordered
              size="small"
              rowKey="item_key"
              loading={preflightPending}
              dataSource={preflight?.items ?? []}
              scroll={{ x: 'max-content', y: 340 }}
              pagination={false}
              rowSelection={{
                selectedRowKeys: checkedRowKeys,
                onChange: keys => setCheckedRowKeys(keys.map(String)),
              }}
              columns={step3Columns}
            />

            {(preflight?.blocked_count ?? 0) > 0 && (
              <Alert
                type="warning"
                showIcon
                title={`有 ${preflight?.blocked_count} 名人员信息未通过核对`}
                description={
                  <Checkbox
                    checked={skipBlocked}
                    onChange={e => setSkipBlocked(e.target.checked)}
                  >
                    跳过暂不可发送人员（{preflight?.blocked_count} 人），仅发送其余 {preflight?.sendable_count} 人
                  </Checkbox>
                }
              />
            )}

            {preflight && preflight.sendable_count === 0 && (
              <Alert
                type="error"
                showIcon
                title="可发送人数为 0，请修正异常字段后再继续"
              />
            )}

            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <Button onClick={() => setStep(1)}>上一步</Button>
              <Button
                type="primary"
                loading={preflightPending || previewLoading}
                onClick={() => {
                  void runPreflight(overridesByKey, templateOverrideByKey, latest => {
                    const nextSendable = (latest.items ?? []).filter(r => !r.skip && !r.blocked);
                    if (
                      nextSendable.length === 0 ||
                      (latest.blocked_count > 0 && !skipBlocked)
                    ) {
                      return;
                    }
                    setStep(3);
                    void runSamplePreview(
                      nextSendable[0].item_key,
                      overridesByKey,
                      templateOverrideByKey,
                    );
                  });
                }}
              >
                下一步：预览合同效果
              </Button>
            </div>
          </div>
        )}

        {/* Step 4: First sendable person sample PDF preview */}
        {step === 3 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
            <Alert
              type="info"
              showIcon
              title={`即将发送 ${sendableItems.length} 人${skippedOrBlockedItems.length > 0 ? `，已跳过 ${skippedOrBlockedItems.length} 人` : ''}`}
              description={
                skippedOrBlockedItems.length > 0
                  ? `跳过名单：${skippedOrBlockedItems
                      .map(r => `${r.person_name || r.item_key}（${r.skip_reason || (r.blockers ?? []).join('；')}）`)
                      .join('、')}`
                  : '以下为首位可发送人员的真实 Word 填词转 PDF 样例预览，不会消耗法大大额度。'
              }
            />

            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
              <Typography.Text>切换样例预览人员（不改变发送范围）：</Typography.Text>
              <Select
                aria-label="切换样例预览人员"
                style={{ width: 260 }}
                loading={previewLoading}
                value={sampleItemKey || sendableItems[0]?.item_key}
                onChange={val => {
                  setSampleItemKey(val);
                  void runSamplePreview(val);
                }}
                options={sendableItems.map(r => ({
                  value: r.item_key,
                  label: `${r.person_name}${r.employee_no ? ` (${r.employee_no})` : ''}`,
                }))}
              />
              {previewPages > 0 && <Tag color="blue">共 {previewPages} 页</Tag>}
            </div>

            {previewError && (
              <Alert type="error" showIcon title={previewError.message} />
            )}
            {dispatchMut.error && (
              <Alert type="error" showIcon title={dispatchMut.error.message} />
            )}

            <div
              style={{
                border: '1px solid #d9d9d9',
                borderRadius: 6,
                minHeight: 420,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                overflow: 'hidden',
                background: '#fafafa',
              }}
            >
              {previewLoading ? (
                <Spin description="正在实时渲染样例 PDF..." />
              ) : previewBlobUrl ? (
                <iframe
                  title="合同样例 PDF 预览"
                  src={previewBlobUrl}
                  style={{ width: '100%', height: 460, border: 'none' }}
                />
              ) : (
                <Typography.Text type="secondary">暂无预览内容</Typography.Text>
              )}
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <Button
                onClick={() => {
                  clearPreviewBlob();
                  setStep(2);
                }}
              >
                返回修改字段（将重新预览）
              </Button>
              <Button
                type="primary"
                disabled={!previewFingerprint || previewLoading}
                loading={dispatchMut.pending}
                onClick={() => void handleConfirmDispatch()}
              >
                确认发送（{sendableItems.length} 人）
              </Button>
            </div>
          </div>
        )}

        {/* Step 5: Dispatch result */}
        {step === 4 && batchResult && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
            <Alert
              type="success"
              showIcon
              title={`批量发送任务 #${batchResult.id} 已创建`}
              description={`总计 ${batchResult.total_count} 人：排队 ${batchResult.queued_count}、已发送 ${batchResult.dispatched_count}、已签 ${batchResult.signed_count}、失败 ${batchResult.failed_count}、待核对 ${batchResult.needs_review_count}、已跳过 ${batchResult.skipped_count}。`}
              action={
                <Button size="small" loading={refreshBatchMut.pending} onClick={() => void handleRefreshResult()}>
                  刷新进度
                </Button>
              }
            />

            {refreshBatchMut.error && (
              <Alert type="error" showIcon title={refreshBatchMut.error.message} />
            )}

            {signingUrlMut.error && (
              <Alert type="error" showIcon title={signingUrlMut.error.message} />
            )}

            {retryItemMut.error && (
              <Alert type="error" showIcon title={retryItemMut.error.message} />
            )}

            <Table<ContractDispatchBatchItem>
              bordered
              size="small"
              rowKey="id"
              dataSource={batchResult.items}
              scroll={{ x: 'max-content', y: 320 }}
              pagination={false}
              columns={[
                { title: '姓名', dataIndex: 'person_name', width: 100 },
                { title: '员工编号', dataIndex: 'employee_no', width: 120, render: v => v || '—' },
                { title: '合同模板', dataIndex: 'template_name', width: 170, render: v => v || '—' },
                {
                  title: '发送状态',
                  dataIndex: 'item_status',
                  width: 110,
                  render: (st: string) => {
                    const meta = ITEM_STATUS_META[st] ?? { label: '状态待识别', color: 'default' };
                    return <Tag color={meta.color}>{meta.label}</Tag>;
                  },
                },
                { title: '法大大任务号', dataIndex: 'task_id', width: 160, render: v => v || '—' },
                {
                  title: '原因 / 备注',
                  width: 220,
                  render: (_, row) => row.error_message || row.template_switch_reason || '—',
                },
                {
                  title: '操作',
                  fixed: 'right',
                  width: 170,
                  render: (_, row) => {
                    const hasAction =
                      (row.can_get_signing_url && row.contract_id) || row.can_retry;
                    return (
                      <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                        {row.can_get_signing_url && row.contract_id && (
                          <Button
                            type="link"
                            size="small"
                            loading={copyingContractId === row.contract_id}
                            onClick={() => void handleCopySigningUrl(row.contract_id!)}
                          >
                            复制催签链接
                          </Button>
                        )}
                        {row.can_retry && (
                          <Button
                            type="link"
                            size="small"
                            loading={retryingItemId === row.id}
                            onClick={() => void handleRetryBatchItem(row.id)}
                          >
                            重试发单
                          </Button>
                        )}
                        {!hasAction && <Typography.Text type="secondary">—</Typography.Text>}
                      </div>
                    );
                  },
                },
              ]}
            />

            <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
              <Button type="primary" onClick={onClose}>
                完成并关闭
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* Paste people list modal */}
      <Modal
        open={pasteListOpen}
        title="粘贴名单批量加入"
        okText={pasteListResult ? '确认加入所选人员' : '解析名单'}
        confirmLoading={resolvePeopleMut.pending}
        onCancel={() => setPasteListOpen(false)}
        onOk={() => {
          if (pasteListResult) {
            handleApplyPasteList();
          } else {
            void handleResolvePasteList();
          }
        }}
        width={620}
        destroyOnHidden
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <Input.TextArea
            rows={5}
            aria-label="粘贴员工姓名或工号名单"
            placeholder="每行一人，可填姓名、员工编号，或「姓名 员工编号」用于同名消歧"
            value={pasteListText}
            onChange={e => {
              setPasteListText(e.target.value);
              setPasteListResult(null);
            }}
          />
          {resolvePeopleMut.error && (
            <Alert type="error" showIcon title={resolvePeopleMut.error.message} />
          )}
          {pasteListResult && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <Alert
                type="info"
                showIcon
                title={`精确命中 ${pasteListResult.matched.length} 人，同名待消歧 ${pasteListResult.ambiguous.length} 项，未匹配 ${pasteListResult.unmatched.length} 项${pasteListResult.duplicateCount > 0 ? `，自动去重 ${pasteListResult.duplicateCount} 条` : ''}`}
              />
              {pasteListResult.ambiguous.map(amb => (
                <div
                  key={amb.token}
                  style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}
                >
                  <Tag color="warning">同名：{amb.token}</Tag>
                  <Select
                    placeholder="请选择对应员工（按工号消歧）"
                    style={{ minWidth: 280 }}
                    value={disambiguateChoices[amb.token]}
                    onChange={val =>
                      setDisambiguateChoices(prev => ({ ...prev, [amb.token]: val }))
                    }
                    options={amb.candidates.map(c => ({
                      value: c.person_id,
                      label: `${c.name}（${c.employee_no || '无工号'} / ${c.department_name || '无部门'}）`,
                    }))}
                  />
                </div>
              ))}
              {pasteListResult.unmatched.length > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  title="未匹配名单"
                  description={pasteListResult.unmatched.join('、')}
                />
              )}
            </div>
          )}
        </div>
      </Modal>

      {/* Bulk same value modal */}
      <Modal
        open={bulkSameOpen}
        title="批量填相同内容"
        okText="应用填充"
        onCancel={() => setBulkSameOpen(false)}
        onOk={handleApplyBulkSame}
        destroyOnHidden
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <Select
            aria-label="批量填充目标字段"
            placeholder="选择要批量填充的可编辑字段"
            value={bulkSameField || undefined}
            onChange={setBulkSameField}
            options={editableVariables.map(v => ({
              value: v,
              label: personalUniqueSet.has(v)
                ? `${v}（个人唯一字段，禁止多人同值填充）`
                : v,
              disabled: personalUniqueSet.has(v),
            }))}
          />
          <Input
            aria-label="统一填充值"
            placeholder="输入要统一填入的值"
            value={bulkSameValue}
            onChange={e => setBulkSameValue(e.target.value)}
          />
          <Checkbox
            checked={bulkSameOnlyBlank}
            onChange={e => setBulkSameOnlyBlank(e.target.checked)}
          >
            仅填空白（取消勾选将覆盖已选人员原有的可编辑值）
          </Checkbox>
          <Typography.Text type="secondary">
            已勾选 {bulkSameTargets.length} 人，本次实际将填充 {bulkSameEffectiveCount} 人。
          </Typography.Text>
        </div>
      </Modal>

      {/* Bulk Excel single-column paste modal */}
      <Modal
        open={bulkPasteOpen}
        title="批量填不同内容（Excel 单列粘贴）"
        okText="确认应用"
        okButtonProps={{ disabled: !bulkPasteField || !bulkPasteParsed || !bulkPasteParsed.ok }}
        onCancel={() => setBulkPasteOpen(false)}
        onOk={handleApplyBulkPaste}
        width={640}
        destroyOnHidden
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <Select
            aria-label="单列粘贴目标字段"
            placeholder="选择目标字段"
            value={bulkPasteField || undefined}
            onChange={setBulkPasteField}
            options={editableVariables.map(v => ({ value: v, label: v }))}
          />
          <Typography.Text type="secondary">
            请从 Excel 复制单列共 {bulkPasteTargets.length} 行粘贴至下方（中间空行将保留原值，不会导致后续人员错位）：
          </Typography.Text>
          <Input.TextArea
            rows={6}
            aria-label="粘贴 Excel 单列内容"
            placeholder={`每行对应 1 人，共 ${bulkPasteTargets.length} 行`}
            value={bulkPasteText}
            onChange={e => setBulkPasteText(e.target.value)}
          />
          {bulkPasteParsed && !bulkPasteParsed.ok && (
            <Alert type="error" showIcon title={bulkPasteParsed.error} />
          )}
          {bulkPasteParsed && bulkPasteParsed.ok && (
            <Table
              bordered
              size="small"
              pagination={false}
              scroll={{ x: 'max-content', y: 200 }}
              rowKey="key"
              dataSource={bulkPasteTargets.map((row, idx) => ({
                key: row.item_key,
                name: row.person_name || row.item_key,
                before: getLiveCellValue(row, bulkPasteField),
                pasted: bulkPasteParsed.values[idx],
              }))}
              columns={[
                { title: '姓名', dataIndex: 'name', width: 120 },
                { title: '原值', dataIndex: 'before', render: v => v || '—' },
                {
                  title: '应用后',
                  dataIndex: 'pasted',
                  render: (v: string, rec) =>
                    v ? (
                      <Typography.Text strong>{v}</Typography.Text>
                    ) : (
                      <Tag>空行保留原值：{rec.before || '空'}</Tag>
                    ),
                },
              ]}
            />
          )}
        </div>
      </Modal>

      {/* Row template switch modal */}
      <Modal
        open={switchRowKey !== null}
        title="切换单人合同模板"
        okText="确认切换"
        onCancel={() => setSwitchRowKey(null)}
        onOk={handleSaveRowTemplateSwitch}
        destroyOnHidden
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {templatesState.error && (
            <Alert type="error" showIcon title={templatesState.error.message} />
          )}
          <Select
            aria-label="选择新合同模板"
            placeholder="选择已发布模板"
            value={switchTemplateId ?? undefined}
            onChange={setSwitchTemplateId}
            options={templates.map(t => ({
              value: t.id,
              label: `${t.name}（${t.contract_type} / v${t.current_version_no ?? 1}）`,
            }))}
          />
          <Input.TextArea
            rows={3}
            aria-label="模板切换原因"
            placeholder="请填写切换非规则推荐模板的原因（必填）"
            value={switchReason}
            onChange={e => setSwitchReason(e.target.value)}
          />
        </div>
      </Modal>
    </Modal>
  );
}

export function ContractBatchDispatchModal({
  open,
  ...rest
}: ContractBatchDispatchModalProps) {
  if (!open) return null;
  return <ContractBatchDispatchModalBody {...rest} />;
}
