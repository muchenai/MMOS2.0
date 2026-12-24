import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Input,
  Modal,
  Radio,
  Select,
  Space,
  Spin,
  Steps,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import { useMutation, useResource } from '../projects/useResource';
import {
  contractDispatchApi,
  parseSingleColumnPaste,
  type ResolvedBatchPerson,
} from './contractDispatchApi';
import {
  certificatesApi,
  type CertificateBatchDetail,
  type CertificateBatchItemIn,
  type CertificateBatchPreflightItem,
  type CertificateBatchPreflightOut,
  type CertificateDispatchTemplateOption,
  type CertificateRecordItem,
} from './certificatesApi';
import { formatDeliveryErrorReason, formatEmploymentStatus } from './contractPresentation';

const RECORD_STATUS_META: Record<string, { label: string; color: string }> = {
  NEEDS_REVIEW: { label: '人工复核', color: 'warning' },
  SKIPPED: { label: '已跳过', color: 'default' },
  QUEUED: { label: '排队推送中', color: 'processing' },
  SENDING: { label: '推送中', color: 'processing' },
  SENT: { label: '已送达本人', color: 'success' },
  FAILED: { label: '发送失败', color: 'error' },
  RESULT_PENDING: { label: '结果待查', color: 'orange' },
};

const APP_APPROVAL_LABEL: Record<string, string> = {
  APPROVED: '已通过',
  PENDING: '审批中',
  REJECTED: '已驳回',
};

function isAbortError(err: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) return true;
  return err instanceof Error && err.name === 'AbortError';
}

function makeIdempotencyKey(): string {
  const rand =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  return `cert-batch-${rand}`;
}

export function CertificateBatchDispatchModal({
  open,
  initialTemplateId = null,
  onClose,
  onCompleted,
}: {
  open: boolean;
  initialTemplateId?: number | null;
  onClose: () => void;
  onCompleted?: (batch: CertificateBatchDetail) => void;
}) {
  if (!open) return null;
  return (
    <CertificateBatchDispatchModalInner
      key={`cert-batch-${initialTemplateId ?? 'none'}`}
      initialTemplateId={initialTemplateId}
      onClose={onClose}
      onCompleted={onCompleted}
    />
  );
}

function CertificateBatchDispatchModalInner({
  initialTemplateId,
  onClose,
  onCompleted,
}: {
  initialTemplateId: number | null;
  onClose: () => void;
  onCompleted?: (batch: CertificateBatchDetail) => void;
}) {
  const open = true;
  const [step, setStep] = useState(0);
  const [selectedTemplateId, setSelectedTemplateId] = useState<number | null>(initialTemplateId);

  // Step 2: 选人与粘贴名单
  const [searchText, setSearchText] = useState('');
  const [searchPage, setSearchPage] = useState(1);
  const [searchResults, setSearchResults] = useState<ResolvedBatchPerson[]>([]);
  const [searchTotal, setSearchTotal] = useState(0);
  const [selectedPeople, setSelectedPeople] = useState<ResolvedBatchPerson[]>([]);
  const selectedPeopleRef = useRef<ResolvedBatchPerson[]>([]);
  const searchSeqRef = useRef(0);
  const searchAbortRef = useRef<AbortController | null>(null);
  const [pasteText, setPasteText] = useState('');
  const [pasteFeedback, setPasteFeedback] = useState<{
    duplicateCount: number;
    unmatched: string[];
    ambiguous: { token: string; candidates: ResolvedBatchPerson[] }[];
  } | null>(null);
  const [loadedSearchKey, setLoadedSearchKey] = useState<string | null>(null);
  const currentSearchKey = `${searchPage}:${searchText.trim()}`;
  const searchPending = open && step === 1 && loadedSearchKey !== currentSearchKey;
  const pasteMut = useMutation();

  // Step 3: 逐人预检与填报
  const [preflight, setPreflight] = useState<CertificateBatchPreflightOut | null>(null);
  const [overridesByKey, setOverridesByKey] = useState<Record<string, Record<string, string>>>({});
  const [appIdByKey, setAppIdByKey] = useState<Record<string, number | undefined>>({});
  const [manualAppNoByKey, setManualAppNoByKey] = useState<Record<string, string>>({});
  const [manualNoteByKey, setManualNoteByKey] = useState<Record<string, string>>({});
  const [skipByKey, setSkipByKey] = useState<Record<string, boolean>>({});
  const [skipReasonByKey, setSkipReasonByKey] = useState<Record<string, string>>({});
  const [skipBlocked, setSkipBlocked] = useState(false);
  const [overridesDirty, setOverridesDirty] = useState(false);

  // 批量填同一值 & Excel 单列粘贴
  const [bulkVar, setBulkVar] = useState<string | undefined>();
  const [bulkValue, setBulkValue] = useState('');
  const [bulkMode, setBulkMode] = useState<'blank_only' | 'overwrite_all'>('blank_only');
  const [pasteColOpen, setPasteColOpen] = useState(false);
  const [pasteColVar, setPasteColVar] = useState<string | undefined>();
  const [pasteColRaw, setPasteColRaw] = useState('');

  // Step 4: 样例预览与持久幂等键（同一预览快照重复点击确认复用同一个 key）
  const [idempotencyKey, setIdempotencyKey] = useState<string>(makeIdempotencyKey);
  const [previewBlobUrl, setPreviewBlobUrl] = useState<string | null>(null);
  const [previewPages, setPreviewPages] = useState(0);
  const [previewFingerprint, setPreviewFingerprint] = useState('');
  const [previewToken, setPreviewToken] = useState('');
  const [previewSampleKey, setPreviewSampleKey] = useState('');
  const [previewSamplePersonId, setPreviewSamplePersonId] = useState<number | null>(null);
  const [previewPending, setPreviewPending] = useState(false);
  const [previewError, setPreviewError] = useState<Error | null>(null);
  const previewReqRef = useRef(0);
  const previewAbortRef = useRef<AbortController | null>(null);

  // Step 5: 结果
  const [batchResult, setBatchResult] = useState<CertificateBatchDetail | null>(null);

  const preflightMut = useMutation();
  const dispatchMut = useMutation();
  const refreshMut = useMutation();

  const loadTemplateOptions = useCallback(
    (signal: AbortSignal) =>
      open ? certificatesApi.dispatchOptions(signal) : Promise.resolve(null),
    [open],
  );
  const tplState = useResource(loadTemplateOptions, { refreshOnPermissionsChanged: true });
  const templateOptions: CertificateDispatchTemplateOption[] = useMemo(
    () => tplState.data?.items ?? [],
    [tplState.data],
  );

  const selectedTemplate = useMemo(
    () => templateOptions.find(t => t.id === selectedTemplateId) ?? null,
    [templateOptions, selectedTemplateId],
  );

  useEffect(() => {
    return () => {
      previewReqRef.current += 1;
      previewAbortRef.current?.abort();
      searchSeqRef.current += 1;
      searchAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    return () => {
      if (previewBlobUrl) URL.revokeObjectURL(previewBlobUrl);
    };
  }, [previewBlobUrl]);

  function invalidatePreviewState() {
    previewReqRef.current += 1;
    previewAbortRef.current?.abort();
    previewAbortRef.current = null;
    if (previewBlobUrl) URL.revokeObjectURL(previewBlobUrl);
    setPreviewBlobUrl(null);
    setPreviewPages(0);
    setPreviewFingerprint('');
    setPreviewToken('');
    setPreviewSampleKey('');
    setPreviewSamplePersonId(null);
    setPreviewPending(false);
    setPreviewError(null);
    setIdempotencyKey(makeIdempotencyKey());
    dispatchMut.reset();
  }

  function markStep3Dirty() {
    setOverridesDirty(true);
    setPreviewFingerprint('');
    setPreviewToken('');
    setIdempotencyKey(makeIdempotencyKey());
  }

  function handleSelectTemplate(nextTemplateId: number) {
    setSelectedTemplateId(nextTemplateId);
    setPreflight(null);
    setOverridesByKey({});
    setAppIdByKey({});
    setManualAppNoByKey({});
    setManualNoteByKey({});
    setSkipByKey({});
    setSkipReasonByKey({});
    setSkipBlocked(false);
    setOverridesDirty(false);
    setBulkVar(undefined);
    setBulkValue('');
    invalidatePreviewState();
  }

  useEffect(() => {
    if (!open || step !== 1) return;
    searchAbortRef.current?.abort();
    const controller = new AbortController();
    searchAbortRef.current = controller;
    const seq = ++searchSeqRef.current;
    const query = searchText.trim();
    const key = `${searchPage}:${query}`;
    contractDispatchApi
      .resolvePeople(
        {
          query,
          page: searchPage,
          page_size: 20,
          limit: 20,
        },
        controller.signal,
      )
      .then(res => {
        if (searchSeqRef.current !== seq || controller.signal.aborted) return;
        setSearchResults(res.matched ?? []);
        setSearchTotal(res.total ?? 0);
        setLoadedSearchKey(key);
      })
      .catch(err => {
        if (isAbortError(err, controller.signal) || searchSeqRef.current !== seq) return;
        setLoadedSearchKey(key);
        message.error(err instanceof Error ? err.message : '人员搜索失败，请重试');
      });
    return () => {
      searchSeqRef.current += 1;
      controller.abort();
    };
  }, [open, step, searchPage, searchText]);

  function addPeopleCapped(people: ResolvedBatchPerson[]) {
    const map = new Map(selectedPeopleRef.current.map(p => [p.person_id, p]));
    let overflow = false;
    for (const p of people) {
      if (!map.has(p.person_id)) {
        if (map.size >= 100) {
          overflow = true;
          break;
        }
        map.set(p.person_id, p);
      }
    }
    const nextList = Array.from(map.values());
    selectedPeopleRef.current = nextList;
    setSelectedPeople(nextList);
    markStep3Dirty();
    if (overflow) {
      message.warning('单批最多支持 100 人，超出人员未加入');
    }
  }

  async function handlePasteResolve() {
    const lines = pasteText
      .split(/\r?\n/)
      .map(s => s.trim())
      .filter(Boolean);
    if (!lines.length) {
      message.warning('请先粘贴姓名或工号名单（每行一人）');
      return;
    }
    await pasteMut.run(
      () =>
        contractDispatchApi.resolvePeople({
          query: '',
          page: 1,
          limit: 200,
          raw_lines: lines,
        }),
      res => {
        if (res.matched?.length) addPeopleCapped(res.matched);
        setPasteFeedback({
          duplicateCount: res.duplicate_count ?? 0,
          unmatched: res.unmatched ?? [],
          ambiguous: (res.ambiguous ?? []).map(a => ({
            token: a.token,
            candidates: a.candidates ?? [],
          })),
        });
      },
    );
  }

  function buildBatchItemsPayload(
    overridesMap: Record<string, Record<string, string>> = overridesByKey,
  ): CertificateBatchItemIn[] {
    return selectedPeople.map(p => {
      const key = `person:${p.person_id}`;
      return {
        item_key: key,
        person_id: p.person_id,
        application_id: appIdByKey[key] ?? null,
        manual_application_no: manualAppNoByKey[key] ?? '',
        manual_evidence_note: manualNoteByKey[key] ?? '',
        field_overrides: overridesMap[key] ?? {},
        skip: Boolean(skipByKey[key]),
        skip_reason: skipReasonByKey[key] ?? '',
      };
    });
  }

  async function runPreflight(
    moveToStep3 = false,
    overridesMap?: Record<string, Record<string, string>>,
  ): Promise<CertificateBatchPreflightOut | null> {
    if (!selectedTemplateId) {
      message.warning('请先选择已发布的证明模板');
      return null;
    }
    if (!selectedPeople.length) {
      message.warning('请至少选择 1 名员工');
      return null;
    }
    if (selectedPeople.length > 100) {
      message.error('单批最多支持 100 人，请分批处理');
      return null;
    }
    let latest: CertificateBatchPreflightOut | null = null;
    await preflightMut.run(
      () =>
        certificatesApi.preflightBatch({
          template_id: selectedTemplateId,
          items: buildBatchItemsPayload(overridesMap),
        }),
      res => {
        latest = res;
        setPreflight(res);
        setOverridesDirty(false);
        setIdempotencyKey(makeIdempotencyKey());
        // 同步后端自动命中的 application_id，避免丢失
        setAppIdByKey(prev => {
          const next = { ...prev };
          for (const item of res.items) {
            if (next[item.item_key] === undefined && item.application_id) {
              next[item.item_key] = item.application_id;
            }
          }
          return next;
        });
        if (!bulkVar) {
          const firstBulkable = res.editable_variables.find(
            v => !res.personal_unique_variables.includes(v),
          );
          if (firstBulkable) setBulkVar(firstBulkable);
        }
        if (moveToStep3) setStep(2);
      },
    );
    return latest;
  }

  function handleBulkFill() {
    if (!preflight || !bulkVar) return;
    if (preflight.personal_unique_variables.includes(bulkVar)) {
      message.error(`「${bulkVar}」属于个人唯一字段，禁止批量填同一值覆盖！`);
      return;
    }
    const cleanVal = bulkValue.trim();
    if (!cleanVal) {
      message.warning('请输入要批量填入的值');
      return;
    }
    setOverridesByKey(prev => {
      const next = { ...prev };
      for (const row of preflight.items) {
        if (skipByKey[row.item_key]) continue;
        const meta = row.field_metas?.find(m => m.var === bulkVar);
        if (meta?.readonly) continue;
        const current = (next[row.item_key]?.[bulkVar] ?? row.resolved_fields[bulkVar] ?? '').trim();
        if (bulkMode === 'blank_only' && current) continue;
        next[row.item_key] = { ...(next[row.item_key] ?? {}), [bulkVar]: cleanVal };
      }
      return next;
    });
    markStep3Dirty();
    message.success('已按规则填入，进入下一步或点击「重新核对」时将自动刷新状态');
  }

  function handleApplyPasteColumn() {
    if (!preflight || !pasteColVar) return;
    const parsed = parseSingleColumnPaste(pasteColRaw, preflight.items.length);
    if (!parsed.ok) {
      message.error(parsed.error);
      return;
    }
    setOverridesByKey(prev => {
      const next = { ...prev };
      preflight.items.forEach((row, idx) => {
        const meta = row.field_metas?.find(m => m.var === pasteColVar);
        if (meta?.readonly) return;
        const cellVal = parsed.values[idx];
        if (!cellVal) return; // 空行留空，绝不向上顺移串行
        next[row.item_key] = { ...(next[row.item_key] ?? {}), [pasteColVar]: cellVal };
      });
      return next;
    });
    markStep3Dirty();
    setPasteColOpen(false);
    setPasteColRaw('');
    message.success('已按行号对齐填入（空行已原位保留），请点击「重新核对」或直接进入预览');
  }

  async function runSamplePreview(sampleItemKey?: string) {
    if (!selectedTemplateId) return;
    // 若 Step 3 存在未刷新的改动，先自动重跑预检以同步最新人数、阻断状态与切人列表
    if (overridesDirty && !sampleItemKey) {
      const fresh = await runPreflight(false);
      if (!fresh) return;
      if (fresh.blocked_count > 0 && !skipBlocked) {
        message.warning(`仍有 ${fresh.blocked_count} 条异常阻断行，请先修正或勾选跳过异常行`);
        return;
      }
      if (fresh.sendable_count === 0) {
        message.warning('当前无可发送人员，无法进入样例预览');
        return;
      }
    }
    previewAbortRef.current?.abort();
    const controller = new AbortController();
    previewAbortRef.current = controller;
    const reqId = ++previewReqRef.current;
    if (previewBlobUrl) URL.revokeObjectURL(previewBlobUrl);
    setPreviewBlobUrl(null);
    setPreviewPending(true);
    setPreviewError(null);
    try {
      const res = await certificatesApi.previewBatchPdf(
        {
          template_id: selectedTemplateId,
          items: buildBatchItemsPayload(),
          skip_blocked: skipBlocked,
          sample_item_key: sampleItemKey ?? '',
        },
        controller.signal,
      );
      const url = URL.createObjectURL(res.blob);
      if (previewReqRef.current !== reqId || controller.signal.aborted) {
        URL.revokeObjectURL(url);
        return;
      }
      setPreviewBlobUrl(url);
      setPreviewPages(res.pages);
      setPreviewFingerprint(res.fingerprint);
      setPreviewToken(res.previewToken);
      setPreviewSampleKey(res.sampleItemKey);
      setPreviewSamplePersonId(res.samplePersonId);
      setStep(3);
    } catch (err) {
      if (isAbortError(err, controller.signal) || previewReqRef.current !== reqId) return;
      setPreviewError(err instanceof Error ? err : new Error('成品样例预览失败'));
    } finally {
      if (previewReqRef.current === reqId) setPreviewPending(false);
    }
  }

  async function handleConfirmDispatch() {
    if (!selectedTemplateId || !previewFingerprint || !previewToken) {
      message.error('请先完成成品样例预览后再确认发送');
      return;
    }
    await dispatchMut.run(
      () =>
        certificatesApi.dispatchBatch({
          template_id: selectedTemplateId,
          idempotency_key: idempotencyKey,
          preview_fingerprint: previewFingerprint,
          preview_token: previewToken,
          sample_person_id: previewSamplePersonId,
          skip_blocked: skipBlocked,
          items: buildBatchItemsPayload(),
        }),
      res => {
        setBatchResult(res);
        setStep(4);
        onCompleted?.(res);
      },
    );
  }

  async function handleRefreshBatch() {
    if (!batchResult) return;
    await refreshMut.run(
      () => certificatesApi.getBatchDetail(batchResult.id),
      res => setBatchResult(res),
    );
  }

  const bulkableVariables = useMemo(() => {
    if (!preflight) return [];
    return preflight.editable_variables.filter(
      v => !preflight.personal_unique_variables.includes(v),
    );
  }, [preflight]);

  const sendableItems = useMemo(
    () => (preflight?.items ?? []).filter(i => !i.skip && !i.blocked),
    [preflight],
  );

  const isResignationCert = useMemo(
    () => Boolean(preflight?.certificate_type?.includes('离职证明')),
    [preflight],
  );

  return (
    <Modal
      open={open}
      destroyOnHidden
      title="批量开具证明（5 步标准流 · 飞书机器人单聊推送本人）"
      width={1120}
      styles={{ body: { maxHeight: 'calc(100vh - 220px)', overflowY: 'auto' } }}
      onCancel={onClose}
      footer={null}
    >
      <Steps
        size="small"
        current={step}
        style={{ marginBottom: 16 }}
        items={[
          { title: '选证明模板' },
          { title: '选人与粘贴名单' },
          { title: '逐人核对与填报' },
          { title: '成品样例预览' },
          { title: '批量推送结果' },
        ]}
      />

      {/* Step 1: 选证明模板 */}
      {step === 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <Alert
            type="info"
            showIcon
            title="投递渠道锁定：飞书机器人单聊推送本人"
            description="系统将自动核验每位员工在 HR 企业飞书应用下的唯一在用账号，成品证明仅以 PDF 私聊发给本人。严禁外部邮箱、群聊或手工输入接收人。"
          />
          {tplState.error && <Alert type="error" showIcon title={tplState.error.message} />}
          <div>
            <Typography.Text strong>选择已发布的证明模板（仅显示已绑定同公司核准底板的模板）</Typography.Text>
            <Select
              aria-label="选择证明模板"
              style={{ width: '100%', marginTop: 6 }}
              placeholder="请选择证明模板"
              loading={tplState.loading}
              value={selectedTemplateId ?? undefined}
              onChange={v => handleSelectTemplate(v)}
              options={templateOptions.map(t => ({
                value: t.id,
                label: `【${t.company_name}】${t.certificate_type} - ${t.name}（v${t.current_version_no ?? 1} · 底板：${t.baseplate_name}）`,
              }))}
            />
          </div>
          {selectedTemplate && (
            <Descriptions size="small" bordered column={2}>
              <Descriptions.Item label="归属公司主体">{selectedTemplate.company_name}</Descriptions.Item>
              <Descriptions.Item label="证明类型">{selectedTemplate.certificate_type}</Descriptions.Item>
              <Descriptions.Item label="生效版本">{`v${selectedTemplate.current_version_no ?? 1}`}</Descriptions.Item>
              <Descriptions.Item label="绑定预盖章底板">{selectedTemplate.baseplate_name}</Descriptions.Item>
            </Descriptions>
          )}
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <Button onClick={onClose}>取消</Button>
            <Button
              type="primary"
              disabled={!selectedTemplateId}
              onClick={() => setStep(1)}
            >
              下一步：选人与粘贴名单
            </Button>
          </div>
        </div>
      )}

      {/* Step 2: 选人与粘贴名单 */}
      {step === 1 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr', gap: 12 }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <Space>
                <Input
                  aria-label="搜索员工姓名或工号"
                  placeholder="搜索员工姓名或工号"
                  allowClear
                  style={{ width: 220 }}
                  value={searchText}
                  onChange={e => {
                    setSearchText(e.target.value);
                    setSearchPage(1);
                  }}
                />
                <Tag color={selectedPeople.length > 100 ? 'error' : 'blue'}>
                  {`已选 ${selectedPeople.length} / 100 人`}
                </Tag>
              </Space>
              <Table<ResolvedBatchPerson>
                rowKey="person_id"
                size="small"
                loading={searchPending}
                dataSource={searchResults}
                pagination={{
                  current: searchPage,
                  pageSize: 20,
                  total: searchTotal,
                  showSizeChanger: false,
                  onChange: setSearchPage,
                }}
                rowSelection={{
                  preserveSelectedRowKeys: true,
                  selectedRowKeys: selectedPeople.map(p => p.person_id),
                  onSelect: (record, selected) => {
                    if (selected) addPeopleCapped([record]);
                    else {
                      const nextList = selectedPeopleRef.current.filter(
                        p => p.person_id !== record.person_id,
                      );
                      selectedPeopleRef.current = nextList;
                      setSelectedPeople(nextList);
                      markStep3Dirty();
                    }
                  },
                  onSelectAll: (selected, _, changeRows) => {
                    if (selected) addPeopleCapped(changeRows);
                    else {
                      const rm = new Set(changeRows.map(r => r.person_id));
                      const nextList = selectedPeopleRef.current.filter(p => !rm.has(p.person_id));
                      selectedPeopleRef.current = nextList;
                      setSelectedPeople(nextList);
                      markStep3Dirty();
                    }
                  },
                }}
                columns={[
                  { title: '工号', dataIndex: 'employee_no', width: 110 },
                  { title: '姓名', dataIndex: 'name', width: 100 },
                  { title: '部门', dataIndex: 'department_name', width: 130 },
                  {
                    title: '状态',
                    dataIndex: 'employment_status',
                    width: 90,
                    render: (v: string) => formatEmploymentStatus(v),
                  },
                ]}
              />
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <Typography.Text strong>批量粘贴姓名 / 工号名单（每行一人，自动去重）</Typography.Text>
              <Input.TextArea
                aria-label="粘贴员工名单"
                rows={6}
                value={pasteText}
                onChange={e => setPasteText(e.target.value)}
                placeholder={'MCE00001\n张三\n李四 MCE00002'}
              />
              <Button loading={pasteMut.pending} onClick={() => void handlePasteResolve()}>
                识别并加入名单
              </Button>
              {pasteFeedback && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {pasteFeedback.duplicateCount > 0 && (
                    <Alert
                      type="info"
                      showIcon
                      title={`已自动去除 ${pasteFeedback.duplicateCount} 条重复行`}
                    />
                  )}
                  {pasteFeedback.unmatched.length > 0 && (
                    <Alert
                      type="warning"
                      showIcon
                      title={`未匹配 ${pasteFeedback.unmatched.length} 条`}
                      description={pasteFeedback.unmatched.join('、')}
                    />
                  )}
                  {pasteFeedback.ambiguous.map(amb => (
                    <Alert
                      key={amb.token}
                      type="warning"
                      showIcon
                      title={`同名消歧：「${amb.token}」命中多人，请点击工号加入`}
                      description={
                        <Space wrap>
                          {amb.candidates.map(c => (
                            <Button
                              key={c.person_id}
                              size="small"
                              onClick={() => addPeopleCapped([c])}
                            >
                              {`${c.name}（${c.employee_no || c.person_id}）`}
                            </Button>
                          ))}
                        </Space>
                      }
                    />
                  ))}
                </div>
              )}
              {selectedPeople.length > 0 && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, maxHeight: 120, overflowY: 'auto' }}>
                  {selectedPeople.map(p => (
                    <Tag
                      key={p.person_id}
                      closable
                      onClose={() => {
                        const nextList = selectedPeopleRef.current.filter(
                          x => x.person_id !== p.person_id,
                        );
                        selectedPeopleRef.current = nextList;
                        setSelectedPeople(nextList);
                        markStep3Dirty();
                      }}
                    >
                      {`${p.name}${p.employee_no ? `(${p.employee_no})` : ''}`}
                    </Tag>
                  ))}
                </div>
              )}
            </div>
          </div>

          {preflightMut.error && <Alert type="error" showIcon title={preflightMut.error.message} />}
          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
            <Button onClick={() => setStep(0)}>上一步</Button>
            <Button
              type="primary"
              disabled={!selectedPeople.length}
              loading={preflightMut.pending}
              onClick={() => void runPreflight(true)}
            >
              下一步：核对人员信息
            </Button>
          </div>
        </div>
      )}

      {/* Step 3: 逐人预检与填报 */}
      {step === 2 && preflight && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', justifyContent: 'space-between' }}>
            <Space wrap>
              <Tag color="blue">{`总计 ${preflight.total_count} 人`}</Tag>
              <Tag color="success">{`可发送 ${preflight.sendable_count} 人`}</Tag>
              {preflight.blocked_count > 0 && (
                <Tag color="error">{`异常阻断 ${preflight.blocked_count} 人`}</Tag>
              )}
              {preflight.skipped_count > 0 && (
                <Tag>{`已跳过 ${preflight.skipped_count} 人`}</Tag>
              )}
            </Space>
            <Space wrap>
              {bulkableVariables.length > 0 && (
                <>
                  <Select
                    aria-label="选择批量填报字段"
                    size="small"
                    style={{ width: 140 }}
                    placeholder="批量填字段"
                    value={bulkVar}
                    onChange={setBulkVar}
                    options={bulkableVariables.map(v => ({ value: v, label: v }))}
                  />
                  <Input
                    aria-label="批量填报值"
                    size="small"
                    style={{ width: 150 }}
                    placeholder="填入统一值"
                    value={bulkValue}
                    onChange={e => setBulkValue(e.target.value)}
                  />
                  <Radio.Group
                    size="small"
                    value={bulkMode}
                    onChange={e => setBulkMode(e.target.value)}
                    options={[
                      { value: 'blank_only', label: '仅填空白' },
                      { value: 'overwrite_all', label: '覆盖全部' },
                    ]}
                  />
                  <Button size="small" onClick={handleBulkFill}>
                    批量填充
                  </Button>
                </>
              )}
              {preflight.editable_variables.length > 0 && (
                <Button
                  size="small"
                  onClick={() => {
                    setPasteColVar(preflight.editable_variables[0]);
                    setPasteColRaw('');
                    setPasteColOpen(true);
                  }}
                >
                  Excel 单列粘贴
                </Button>
              )}
              <Button size="small" loading={preflightMut.pending} onClick={() => void runPreflight(false)}>
                重新核对
              </Button>
            </Space>
          </div>

          {preflightMut.error && <Alert type="error" showIcon title={preflightMut.error.message} />}
          {previewError && <Alert type="error" showIcon title={previewError.message} />}

          <Table<CertificateBatchPreflightItem>
            rowKey="item_key"
            size="small"
            pagination={false}
            scroll={{ x: 'max-content' }}
            dataSource={preflight.items}
            columns={[
              {
                title: '员工',
                width: 120,
                fixed: 'left',
                render: (_, r) => `${r.person_name}${r.employee_no ? ` (${r.employee_no})` : ''}`,
              },
              {
                title: '反查主体',
                width: 170,
                render: (_, r) =>
                  r.company_name ? <Tag color="blue">{r.company_name}</Tag> : <Tag color="red">无法追溯</Tag>,
              },
              {
                title: '企业飞书账号',
                width: 175,
                render: (_, r) =>
                  r.recipient_ok ? (
                    <Tag color="green">{`已核验 ${r.recipient_receive_id_masked}`}</Tag>
                  ) : (
                    <Tooltip title={r.recipient_error_message}>
                      <Tag color="error">
                        {formatDeliveryErrorReason(r.recipient_error_code, r.recipient_error_message)}
                      </Tag>
                    </Tooltip>
                  ),
              },
              {
                title: '证明申请/凭据',
                width: 260,
                render: (_, r) => {
                  if (isResignationCert) {
                    return <Typography.Text type="secondary">离职证明由双前置自动核验</Typography.Text>;
                  }
                  const approvedApps = r.candidate_applications.filter(
                    a => a.approval_status === 'APPROVED',
                  );
                  const pendingApps = r.candidate_applications.filter(
                    a => a.approval_status === 'PENDING',
                  );
                  if (approvedApps.length === 1 && approvedApps[0].is_approval_readonly) {
                    const only = approvedApps[0];
                    return (
                      <Space size={4} wrap>
                        <Tag color="blue">{`${only.application_no || `#${only.id}`}`}</Tag>
                        <Tag color="green">审批已通过 · 只读</Tag>
                      </Space>
                    );
                  }
                  if (approvedApps.length > 0 || pendingApps.length > 0) {
                    return (
                      <Select
                        size="small"
                        style={{ width: 240 }}
                        placeholder="选择已通过的证明申请"
                        value={appIdByKey[r.item_key] ?? r.application_id ?? undefined}
                        onChange={v => {
                          setAppIdByKey(prev => ({ ...prev, [r.item_key]: v }));
                          markStep3Dirty();
                        }}
                        options={r.candidate_applications.map(a => {
                          const stLabel = APP_APPROVAL_LABEL[a.approval_status] ?? a.approval_status;
                          const roLabel = a.is_approval_readonly ? ' · 只读' : '';
                          return {
                            value: a.id,
                            disabled: a.approval_status !== 'APPROVED',
                            label: `${a.application_no || `#${a.id}`} [${stLabel}${roLabel}]`,
                          };
                        })}
                      />
                    );
                  }
                  return (
                    <Space orientation="vertical" size={4} style={{ width: '100%' }}>
                      {r.candidate_applications.length > 0 && (
                        <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                          仅有历史已驳回记录，可按实际审批凭据补登
                        </Typography.Text>
                      )}
                      <Input
                        aria-label={`申请单号-${r.person_name}`}
                        size="small"
                        placeholder="手工申请单号（必填）"
                        value={manualAppNoByKey[r.item_key] ?? r.manual_application_no}
                        onChange={e => {
                          setManualAppNoByKey(prev => ({ ...prev, [r.item_key]: e.target.value }));
                          markStep3Dirty();
                        }}
                      />
                      <Input
                        aria-label={`审批说明-${r.person_name}`}
                        size="small"
                        placeholder="审批来源/说明凭据（必填）"
                        value={manualNoteByKey[r.item_key] ?? r.manual_evidence_note}
                        onChange={e => {
                          setManualNoteByKey(prev => ({ ...prev, [r.item_key]: e.target.value }));
                          markStep3Dirty();
                        }}
                      />
                    </Space>
                  );
                },
              },
              ...preflight.editable_variables.map(varName => ({
                title: varName,
                width: 175,
                render: (_: unknown, r: CertificateBatchPreflightItem) => {
                  const fieldMeta = r.field_metas?.find(m => m.var === varName);
                  const isReadonly = Boolean(fieldMeta?.readonly);
                  const hasOverride =
                    overridesByKey[r.item_key]?.[varName] !== undefined;
                  const val =
                    overridesByKey[r.item_key]?.[varName] ?? r.resolved_fields[varName] ?? '';
                  return (
                    <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                      <Input
                        aria-label={`${varName}-${r.person_name}`}
                        size="small"
                        disabled={isReadonly}
                        value={val}
                        onChange={e => {
                          setOverridesByKey(prev => ({
                            ...prev,
                            [r.item_key]: {
                              ...(prev[r.item_key] ?? {}),
                              [varName]: e.target.value,
                            },
                          }));
                          markStep3Dirty();
                        }}
                      />
                      {hasOverride && !isReadonly && (
                        <Button
                          type="link"
                          size="small"
                          style={{ padding: 0 }}
                          onClick={() => {
                            const nextOverrides = { ...overridesByKey };
                            const rowMap = { ...(nextOverrides[r.item_key] ?? {}) };
                            delete rowMap[varName];
                            nextOverrides[r.item_key] = rowMap;
                            setOverridesByKey(nextOverrides);
                            markStep3Dirty();
                            void runPreflight(false, nextOverrides);
                          }}
                        >
                          还原
                        </Button>
                      )}
                    </div>
                  );
                },
              })),
              {
                title: '核对状态',
                width: 210,
                render: (_, r) => {
                  if (r.skip) return <Tag>已标记跳过</Tag>;
                  if (r.blocked) {
                    return (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                        {r.blockers.map((b, i) => (
                          <Typography.Text key={i} type="danger" style={{ fontSize: 12 }}>
                            {b}
                          </Typography.Text>
                        ))}
                      </div>
                    );
                  }
                  return <Tag color="success">通过</Tag>;
                },
              },
              {
                title: '跳过',
                fixed: 'right',
                width: 90,
                render: (_, r) => (
                  <Checkbox
                    checked={Boolean(skipByKey[r.item_key])}
                    onChange={e => {
                      const checked = e.target.checked;
                      setSkipByKey(prev => ({ ...prev, [r.item_key]: checked }));
                      if (checked && !skipReasonByKey[r.item_key]) {
                        setSkipReasonByKey(prev => ({
                          ...prev,
                          [r.item_key]: '人事手动跳过本次发送',
                        }));
                      }
                      markStep3Dirty();
                    }}
                  >
                    跳过
                  </Checkbox>
                ),
              },
            ]}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <Space>
              <Button onClick={() => setStep(1)}>上一步</Button>
              {preflight.blocked_count > 0 && (
                <Checkbox
                  checked={skipBlocked}
                  onChange={e => {
                    setSkipBlocked(e.target.checked);
                    setIdempotencyKey(makeIdempotencyKey());
                  }}
                >
                  {`跳过 ${preflight.blocked_count} 条异常阻断行，仅预览并发送正常人员`}
                </Checkbox>
              )}
            </Space>
            <Button
              type="primary"
              loading={preflightMut.pending || previewPending}
              disabled={
                (!overridesDirty && preflight.blocked_count > 0 && !skipBlocked) ||
                (!overridesDirty && preflight.sendable_count === 0)
              }
              onClick={() => void runSamplePreview()}
            >
              下一步：成品样例预览
            </Button>
          </div>
        </div>
      )}

      {/* Step 4: 成品样例预览与确认 */}
      {step === 3 && preflight && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <Alert
            type="info"
            showIcon
            title={`确认推送范围：将向 ${preflight.sendable_count} 人推送【${preflight.company_name} · ${preflight.certificate_type}】（底板：${preflight.baseplate_name}），投递方式锁定为飞书机器人单聊本人`}
            description={
              preflight.skipped_count + (skipBlocked ? preflight.blocked_count : 0) > 0
                ? `本次将跳过 ${preflight.skipped_count + (skipBlocked ? preflight.blocked_count : 0)} 条跳过/异常记录，仅发送核验通过的人员。`
                : '所有已选人员均通过核对与企业飞书账号核验。'
            }
          />
          <Space>
            <Typography.Text>切换预览人员：</Typography.Text>
            <Select
              aria-label="切换样例预览人员"
              style={{ width: 240 }}
              value={previewSampleKey || sendableItems[0]?.item_key}
              onChange={k => void runSamplePreview(k)}
              options={sendableItems.map(r => ({
                value: r.item_key,
                label: `${r.person_name}${r.employee_no ? ` (${r.employee_no})` : ''}`,
              }))}
            />
            {previewPages > 0 && <Tag color="blue">{`共 ${previewPages} 页`}</Tag>}
          </Space>
          {previewError && <Alert type="error" showIcon title={previewError.message} />}
          {dispatchMut.error && <Alert type="error" showIcon title={dispatchMut.error.message} />}
          {previewPending && !previewBlobUrl ? (
            <div style={{ padding: 48, textAlign: 'center' }}>
              <Spin description="正在生成叠加预盖章底板的成品样例 PDF..." />
            </div>
          ) : previewBlobUrl ? (
            <iframe
              title="证明批量发送样例预览 PDF"
              src={previewBlobUrl}
              style={{ width: '100%', height: 460, border: '1px solid #e5e7eb', borderRadius: 6 }}
            />
          ) : null}
          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
            <Button
              onClick={() => {
                // 返回上一步即中止在途预览并作废旧预览指纹/令牌，防止竞态弹回
                invalidatePreviewState();
                setStep(2);
              }}
            >
              返回修改（作废当前预览）
            </Button>
            <Button
              type="primary"
              loading={dispatchMut.pending}
              disabled={
                !previewFingerprint ||
                !previewToken ||
                previewPending ||
                Boolean(previewError)
              }
              onClick={() => void handleConfirmDispatch()}
            >
              确认批量开具并推送飞书本人
            </Button>
          </div>
        </div>
      )}

      {/* Step 5: 推送结果 */}
      {step === 4 && batchResult && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <Alert
            type={
              batchResult.failed_count > 0 ||
              batchResult.result_pending_count > 0 ||
              batchResult.needs_review_count > 0
                ? 'warning'
                : 'success'
            }
            showIcon
            title={`批次 #${batchResult.id} 已受理：共 ${batchResult.total_count} 条，已送达 ${batchResult.sent_count}、排队中 ${batchResult.queued_count}、已跳过 ${batchResult.skipped_count}、失败 ${batchResult.failed_count}、结果待查 ${batchResult.result_pending_count}、人工复核 ${batchResult.needs_review_count}`}
          />
          {refreshMut.error && <Alert type="error" showIcon title={refreshMut.error.message} />}
          <Table<CertificateRecordItem>
            rowKey="id"
            size="small"
            pagination={false}
            scroll={{ x: 'max-content' }}
            dataSource={batchResult.records}
            columns={[
              { title: '员工', width: 130, render: (_, r) => `${r.person_name} (${r.employee_no || r.person_id})` },
              { title: '公司主体', dataIndex: 'company_name', width: 180 },
              {
                title: '状态',
                width: 110,
                render: (_, r) => {
                  const meta = RECORD_STATUS_META[r.status] ?? { label: r.status, color: 'default' };
                  return <Tag color={meta.color}>{meta.label}</Tag>;
                },
              },
              { title: '企业飞书账号', dataIndex: 'verified_receive_id_masked', width: 150 },
              { title: '飞书消息 ID', dataIndex: 'latest_message_id', width: 180 },
              { title: '说明/原因', dataIndex: 'skip_or_block_reason', width: 220 },
            ]}
          />
          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
            <Button loading={refreshMut.pending} onClick={() => void handleRefreshBatch()}>
              刷新推送进度
            </Button>
            <Button type="primary" onClick={onClose}>
              完成并关闭
            </Button>
          </div>
        </div>
      )}

      {/* Excel 单列粘贴弹窗（保留空行不串行） */}
      <Modal
        open={pasteColOpen}
        destroyOnHidden
        title="Excel 单列粘贴（严格保留空行不串行）"
        onCancel={() => setPasteColOpen(false)}
        onOk={handleApplyPasteColumn}
        okText="按行号对齐填入"
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <Alert
            type="info"
            showIcon
            title="从 Excel 复制整列直接粘贴到下方；空行将保留原位不填入，绝不会向上顺移串行到下一位员工。"
          />
          <Select
            aria-label="选择粘贴目标字段"
            value={pasteColVar}
            onChange={setPasteColVar}
            options={(preflight?.editable_variables ?? []).map(v => ({ value: v, label: v }))}
          />
          <Input.TextArea
            aria-label="粘贴列内容"
            rows={8}
            value={pasteColRaw}
            onChange={e => setPasteColRaw(e.target.value)}
            placeholder="直接从 Excel 复制单列粘贴，每行对应表格中的同一行员工"
          />
        </div>
      </Modal>
    </Modal>
  );
}
