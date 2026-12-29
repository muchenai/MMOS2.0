import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  DatePicker,
  Descriptions,
  Drawer,
  Form,
  Input,
  Modal,
  Pagination,
  Row,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import type { Dayjs } from 'dayjs';
import dayjs from 'dayjs';
import type { ColumnsType } from 'antd/es/table';
import { createUuid } from '../../shared/api/idempotencyKey';
import { FileUploadButton } from '../../shared/components/FileUploadButton';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { contractDispatchApi, type ResolvedBatchPerson } from './contractDispatchApi';
import { formatEmploymentType } from './contractPresentation';
import {
  contractScenariosApi,
  type CrossCompanyResignBatchDispatchOut,
  type CrossCompanyResignBatchPreflightItem,
  type CrossCompanyResignBatchPreflightOut,
  type CrossCompanyResignBatchResultItem,
  type CrossCompanyResignBatchSkippedItem,
  type CrossCompanyResignPersonOverrideBody,
  type CrossCompanyResignPreflightOut,
  type HistoricalBackfillBatchOut,
  type MissingMainContractPerson,
  type PersonScenarioContractItem,
  type SocialSecurityConfirmation,
  type SocialSecurityConfirmationBatchCreateOut,
  type SocialSecurityConfirmationBatchFailedItem,
} from './contractScenariosApi';

const MAX_BACKFILL_PDF_BYTES = 10 * 1024 * 1024;

function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const raw = typeof reader.result === 'string' ? reader.result : '';
      const commaIdx = raw.indexOf(',');
      resolve(commaIdx >= 0 ? raw.slice(commaIdx + 1) : raw);
    };
    reader.onerror = () => reject(new Error('读取 PDF 文件失败，请重新选择'));
    reader.readAsDataURL(file);
  });
}

type CrossCompanyDocPlan = CrossCompanyResignPreflightOut['termination_document'];
type HistoricalBackfillResultRow = NonNullable<HistoricalBackfillBatchOut['results']>[number];

const BACKFILL_OUTCOME_META: Record<string, { label: string; color: string }> = {
  bound: { label: '已绑定', color: 'green' },
  pending_review: { label: '待核对', color: 'warning' },
  duplicate: { label: '已存在（自动跳过）', color: 'default' },
  error: { label: '异常', color: 'red' },
};

export interface ContractSpecialScenariosTabProps {
  canDispatch: boolean;
  canAddHistorical?: boolean;
}

interface CrossCompanyBatchFormValues {
  person_ids: number[];
  source_company_id?: number;
  new_company_id: number;
  new_starts_on: string | Dayjs;
  termination_template_id: number;
  new_contract_template_id: number;
}

interface CrossCompanyPersonOverrideState {
  original_contract_id?: number;
  termination_field_overrides: Record<string, string>;
  new_contract_field_overrides: Record<string, string>;
}

interface SocialSecurityBatchFormValues {
  person_ids: number[];
  company_id?: number;
  labor_relation_stage: 'PLANNED' | 'ESTABLISHED';
  reason_code:
    | 'PRIOR_EMPLOYER_NOT_STOPPED'
    | 'FLEXIBLE_EMPLOYMENT_TRANSITION'
    | 'CROSS_REGION_TRANSFER'
    | 'OTHER';
  other_reason_detail?: string;
  material_deadline: string | Dayjs;
  template_id?: number;
  note?: string;
}

interface PastePeopleResultState {
  matched: ResolvedBatchPerson[];
  ambiguous: Array<{ token: string; candidates: ResolvedBatchPerson[] }>;
  unmatched: string[];
  duplicateCount: number;
}

interface BackfillFormValues {
  employee_no?: string;
  person_id?: number;
  company_id?: number;
  contract_category: 'MAIN' | 'AUXILIARY' | 'TERMINATION' | 'SPECIAL_CONFIRMATION';
  contract_type: string;
  contract_number?: string;
  term_type: 'fixed' | 'open_ended';
  starts_on?: string | Dayjs;
  ends_on?: string | Dayjs;
  signed_at?: string | Dayjs;
  terminates_contract_id?: number;
  termination_effective_on?: string | Dayjs;
  reason: string;
}

export function ContractSpecialScenariosTab({
  canDispatch,
  canAddHistorical = false,
}: ContractSpecialScenariosTabProps) {
  const canBackfill = canDispatch || canAddHistorical;
  const loadOptions = useCallback(
    (signal: AbortSignal) => contractScenariosApi.options(signal),
    [],
  );
  const optionsState = useResource(loadOptions, { refreshOnPermissionsChanged: true });
  const companies = (optionsState.data?.companies ?? []) as Array<{ id: number; name: string }>;
  const templates = (optionsState.data?.templates ?? []) as Array<{
    id: number;
    name: string;
    contract_type: string;
    current_version_no?: number;
  }>;

  // 共用员工搜索下拉 + 粘贴名单批量添加（杜绝手填纯数字数据库主键 ID）
  const [personOptions, setPersonOptions] = useState<ResolvedBatchPerson[]>([]);
  const [knownPeopleById, setKnownPeopleById] = useState<Record<number, ResolvedBatchPerson>>({});
  const [personSearching, setPersonSearching] = useState(false);
  const personSearchSeqRef = useRef(0);
  const personSearchAbortRef = useRef<AbortController | null>(null);

  const [pasteTarget, setPasteTarget] = useState<'cc' | 'ss' | null>(null);
  const [pasteText, setPasteText] = useState('');
  const [pasteResult, setPasteResult] = useState<PastePeopleResultState | null>(null);
  const [pasteDisambiguate, setPasteDisambiguate] = useState<Record<string, number>>({});
  const pasteResolveMut = useMutation();

  const [bfContracts, setBfContracts] = useState<PersonScenarioContractItem[]>([]);
  const [bfContractsLoading, setBfContractsLoading] = useState(false);
  const bfContractSeqRef = useRef(0);
  const bfContractAbortRef = useRef<AbortController | null>(null);

  const rememberPeople = useCallback((people: ResolvedBatchPerson[]) => {
    if (!people.length) return;
    setKnownPeopleById(prev => {
      const next = { ...prev };
      for (const p of people) {
        next[p.person_id] = p;
      }
      return next;
    });
  }, []);

  const searchPeople = useCallback(
    async (q: string) => {
      personSearchAbortRef.current?.abort();
      const controller = new AbortController();
      personSearchAbortRef.current = controller;
      const seq = ++personSearchSeqRef.current;
      setPersonSearching(true);
      try {
        const res = await contractDispatchApi.resolvePeople(
          { query: q.trim(), page: 1, limit: 30 },
          controller.signal,
        );
        if (personSearchSeqRef.current !== seq || controller.signal.aborted) return;
        const matched = res.matched ?? [];
        setPersonOptions(matched);
        rememberPeople(matched);
      } catch (err) {
        if (
          controller.signal.aborted ||
          (err instanceof Error && err.name === 'AbortError') ||
          personSearchSeqRef.current !== seq
        ) {
          return;
        }
        message.error(err instanceof Error ? err.message : '搜索员工失败，请重试');
      } finally {
        if (personSearchSeqRef.current === seq) setPersonSearching(false);
      }
    },
    [rememberPeople],
  );

  useEffect(() => {
    const controller = new AbortController();
    personSearchAbortRef.current = controller;
    const seq = ++personSearchSeqRef.current;
    void contractDispatchApi
      .resolvePeople({ query: '', page: 1, limit: 30 }, controller.signal)
      .then(res => {
        if (personSearchSeqRef.current !== seq || controller.signal.aborted) return;
        const matched = res.matched ?? [];
        setPersonOptions(matched);
        rememberPeople(matched);
      })
      .catch(() => {
        // 初始列表加载失败时，用户仍可在输入框键入关键词重试搜索
      });
    return () => {
      personSearchSeqRef.current += 1;
      personSearchAbortRef.current?.abort();
      bfContractSeqRef.current += 1;
      bfContractAbortRef.current?.abort();
    };
  }, [rememberPeople]);

  async function loadBfPersonContracts(personId: number | undefined) {
    bfContractAbortRef.current?.abort();
    const seq = ++bfContractSeqRef.current;
    setBfContracts([]);
    if (!personId) {
      setBfContractsLoading(false);
      return;
    }
    const controller = new AbortController();
    bfContractAbortRef.current = controller;
    setBfContractsLoading(true);
    try {
      const res = await contractScenariosApi.listPersonContracts(personId, controller.signal);
      if (bfContractSeqRef.current !== seq || controller.signal.aborted) return;
      setBfContracts(res.items ?? []);
    } catch {
      if (bfContractSeqRef.current === seq) setBfContracts([]);
    } finally {
      if (bfContractSeqRef.current === seq) setBfContractsLoading(false);
    }
  }

  const formatPersonLabel = useCallback(
    (p: ResolvedBatchPerson) =>
      `${p.name}（${p.employee_no || '无工号'}${p.department_name ? ` · ${p.department_name}` : ''}）`,
    [],
  );

  const personSelectOptions = useMemo(() => {
    const seen = new Set<number>();
    const opts: Array<{ value: number; label: string }> = [];
    for (const p of personOptions) {
      seen.add(p.person_id);
      opts.push({ value: p.person_id, label: formatPersonLabel(p) });
    }
    for (const p of Object.values(knownPeopleById)) {
      if (!seen.has(p.person_id)) {
        seen.add(p.person_id);
        opts.push({ value: p.person_id, label: formatPersonLabel(p) });
      }
    }
    return opts;
  }, [personOptions, knownPeopleById, formatPersonLabel]);

  // --- 1. 跨公司换签双文书（支持 1–100 人批量预检与发起） ---
  const [ccForm] = Form.useForm<CrossCompanyBatchFormValues>();
  const ccSelectedPersonIds = Form.useWatch('person_ids', ccForm) ?? [];
  const [ccBatchPlan, setCcBatchPlan] = useState<CrossCompanyResignBatchPreflightOut | null>(null);
  const [ccPerPersonOverrides, setCcPerPersonOverrides] = useState<
    Record<number, CrossCompanyPersonOverrideState>
  >({});
  const [ccOverridesDirty, setCcOverridesDirty] = useState(false);
  const [ccExpandedRowKeys, setCcExpandedRowKeys] = useState<number[]>([]);
  const [ccSkipBlocked, setCcSkipBlocked] = useState(false);
  const [ccIdempotencyKey, setCcIdempotencyKey] = useState<string | null>(null);
  const [ccBatchDispatchResult, setCcBatchDispatchResult] =
    useState<CrossCompanyResignBatchDispatchOut | null>(null);
  const ccPreflightMut = useMutation();
  const ccDispatchMut = useMutation();

  function buildNonEmptyOverrides(source: Record<string, string>): Record<string, string> {
    const out: Record<string, string> = {};
    for (const [k, v] of Object.entries(source)) {
      if (v.trim() !== '') out[k] = v.trim();
    }
    return out;
  }

  function buildPerPersonOverridesPayload(
    personIds: number[],
    source: Record<number, CrossCompanyPersonOverrideState>,
  ): Record<string, CrossCompanyResignPersonOverrideBody> {
    const out: Record<string, CrossCompanyResignPersonOverrideBody> = {};
    for (const pid of personIds) {
      const ov = source[pid];
      if (!ov) continue;
      const termOv = buildNonEmptyOverrides(ov.termination_field_overrides);
      const newOv = buildNonEmptyOverrides(ov.new_contract_field_overrides);
      if (
        ov.original_contract_id !== undefined ||
        Object.keys(termOv).length > 0 ||
        Object.keys(newOv).length > 0
      ) {
        out[String(pid)] = {
          ...(ov.original_contract_id !== undefined
            ? { original_contract_id: ov.original_contract_id }
            : {}),
          termination_field_overrides: termOv,
          new_contract_field_overrides: newOv,
        };
      }
    }
    return out;
  }

  function clearCcStaleState() {
    setCcBatchPlan(null);
    setCcIdempotencyKey(null);
    setCcBatchDispatchResult(null);
    setCcSkipBlocked(false);
    setCcOverridesDirty(false);
    setCcExpandedRowKeys([]);
    ccPreflightMut.reset();
    ccDispatchMut.reset();
  }

  async function handleCcPreflight(
    overrideMap?: Record<number, CrossCompanyPersonOverrideState>,
  ) {
    let values: CrossCompanyBatchFormValues;
    try {
      values = await ccForm.validateFields();
    } catch {
      return;
    }
    const personIds = (values.person_ids ?? []).map(Number);
    if (!personIds.length) return;
    if (personIds.length > 100) {
      message.warning('单次批量跨公司换签最多支持 100 人');
      return;
    }
    const effectiveOverrides = overrideMap ?? ccPerPersonOverrides;
    setCcBatchPlan(null);
    setCcIdempotencyKey(null);
    setCcBatchDispatchResult(null);
    setCcSkipBlocked(false);
    setCcOverridesDirty(false);
    ccDispatchMut.reset();
    await ccPreflightMut.run(
      () =>
        contractScenariosApi.preflightCrossCompanyResignBatch({
          person_ids: personIds,
          source_company_id: values.source_company_id ? Number(values.source_company_id) : null,
          new_company_id: Number(values.new_company_id),
          new_starts_on: dayjs.isDayjs(values.new_starts_on)
            ? values.new_starts_on.format('YYYY-MM-DD')
            : values.new_starts_on,
          termination_template_id: Number(values.termination_template_id),
          new_contract_template_id: Number(values.new_contract_template_id),
          shared_termination_overrides: {},
          shared_new_contract_overrides: {},
          per_person_overrides: buildPerPersonOverridesPayload(personIds, effectiveOverrides),
        }),
      res => {
        setCcBatchPlan(res);
        setCcBatchDispatchResult(null);
        setCcIdempotencyKey(res.sendable_count > 0 ? `cc-batch-${createUuid()}` : null);
        const items = res.items ?? [];
        const autoExpand = items
          .filter(
            it =>
              items.length === 1 ||
              (it.termination_document?.missing_fields?.length ?? 0) > 0 ||
              (it.new_contract_document?.missing_fields?.length ?? 0) > 0,
          )
          .map(it => it.person_id);
        setCcExpandedRowKeys(autoExpand);
      },
    );
  }

  async function handleCcDispatch() {
    let values: CrossCompanyBatchFormValues;
    try {
      values = await ccForm.validateFields();
    } catch {
      return;
    }
    const personIds = (values.person_ids ?? []).map(Number);
    if (!personIds.length) return;
    const idempotencyKey = ccIdempotencyKey ?? `cc-batch-${createUuid()}`;
    if (!ccIdempotencyKey) {
      setCcIdempotencyKey(idempotencyKey);
    }
    await ccDispatchMut.run(
      () =>
        contractScenariosApi.dispatchCrossCompanyResignBatch({
          idempotency_key: idempotencyKey,
          skip_blocked: ccSkipBlocked,
          person_ids: personIds,
          source_company_id: values.source_company_id ? Number(values.source_company_id) : null,
          new_company_id: Number(values.new_company_id),
          new_starts_on: dayjs.isDayjs(values.new_starts_on)
            ? values.new_starts_on.format('YYYY-MM-DD')
            : values.new_starts_on,
          termination_template_id: Number(values.termination_template_id),
          new_contract_template_id: Number(values.new_contract_template_id),
          shared_termination_overrides: {},
          shared_new_contract_overrides: {},
          per_person_overrides: buildPerPersonOverridesPayload(personIds, ccPerPersonOverrides),
        }),
      res => {
        message.success(
          res.dispatched_count > 1
            ? `已批量分体提交 ${res.dispatched_count} 人的跨公司换签双文书`
            : `跨公司换签双文书已分体提交（已发起 ${res.dispatched_count} 人）`,
        );
        setCcBatchDispatchResult(res);
        setCcBatchPlan(null);
        setCcPerPersonOverrides({});
        setCcOverridesDirty(false);
        setCcSkipBlocked(false);
        setCcIdempotencyKey(null);
      },
    );
  }

  // --- 2. 社保专项确认书（支持 1–100 人批量登记） ---
  const [ssForm] = Form.useForm<SocialSecurityBatchFormValues>();
  const [ssFormKey, setSsFormKey] = useState(0);
  const ssSelectedPersonIds = Form.useWatch('person_ids', ssForm) ?? [];
  const ssReasonCode = Form.useWatch('reason_code', ssForm);
  const ssCreateMut = useMutation();
  const [ssBatchResult, setSsBatchResult] =
    useState<SocialSecurityConfirmationBatchCreateOut | null>(null);
  const [ssPage, setSsPage] = useState(1);
  const [ssDetailRow, setSsDetailRow] = useState<SocialSecurityConfirmation | null>(null);
  const loadSsList = useCallback(
    (signal: AbortSignal) =>
      contractScenariosApi.listSocialSecurityConfirmations(
        { offset: (ssPage - 1) * 20, limit: 20 },
        signal,
      ),
    [ssPage],
  );
  const ssListState = useResource(loadSsList, { refreshOnPermissionsChanged: true });

  async function handleSsSubmit(values: SocialSecurityBatchFormValues) {
    const personIds = (values.person_ids ?? []).map(Number);
    if (!personIds.length) return;
    if (personIds.length > 100) {
      message.warning('单次批量登记最多支持 100 人');
      return;
    }
    setSsBatchResult(null);
    await ssCreateMut.run(
      () =>
        contractScenariosApi.batchCreateSocialSecurityConfirmations({
          person_ids: personIds,
          company_id: values.company_id ? Number(values.company_id) : null,
          labor_relation_stage: values.labor_relation_stage,
          reason_code: values.reason_code,
          other_reason_detail: values.other_reason_detail?.trim() ?? '',
          material_deadline: dayjs.isDayjs(values.material_deadline)
            ? values.material_deadline.format('YYYY-MM-DD')
            : values.material_deadline,
          template_id: values.template_id ? Number(values.template_id) : null,
          note: values.note?.trim() ?? '',
        }),
      res => {
        if (res.failed_count === 0) {
          message.success(
            res.succeeded_count > 1
              ? `已批量登记留档 ${res.succeeded_count} 份社保专项确认书`
              : '社保专项确认书已登记留档',
          );
          setSsBatchResult(null);
          ssForm.resetFields();
          ssForm.setFields([
            { name: 'person_ids', value: [], errors: [] },
            { name: 'company_id', value: undefined, errors: [] },
            { name: 'labor_relation_stage', value: 'ESTABLISHED', errors: [] },
            { name: 'reason_code', value: 'PRIOR_EMPLOYER_NOT_STOPPED', errors: [] },
            { name: 'other_reason_detail', value: '', errors: [] },
            { name: 'material_deadline', value: undefined, errors: [] },
            { name: 'template_id', value: undefined, errors: [] },
            { name: 'note', value: '', errors: [] },
          ]);
          setSsFormKey(k => k + 1);
          ssListState.reload();
        } else {
          setSsBatchResult(res);
          const failedIds = (res.failed_items ?? []).map(f => f.person_id);
          ssForm.setFieldValue('person_ids', failedIds);
          if (res.succeeded_count > 0) {
            message.warning(
              `成功登记 ${res.succeeded_count} 人，${res.failed_count} 人登记失败，已保留失败人员以便修正`,
            );
            ssListState.reload();
          } else {
            message.error(`全部 ${res.failed_count} 人登记失败，请核对下方失败原因`);
          }
        }
      },
    );
  }

  function openPasteModal(target: 'cc' | 'ss') {
    setPasteTarget(target);
    setPasteText('');
    setPasteResult(null);
    setPasteDisambiguate({});
    pasteResolveMut.reset();
  }

  async function handleResolvePastePeople() {
    const lines = pasteText
      .replace(/\r\n/g, '\n')
      .split('\n')
      .map(s => s.trim())
      .filter(Boolean);
    if (!lines.length) {
      message.warning('请粘贴至少一行姓名或员工编号');
      return;
    }
    await pasteResolveMut.run(
      () => contractDispatchApi.resolvePeople({ query: '', page: 1, limit: 200, raw_lines: lines }),
      res => {
        const matched = res.matched ?? [];
        const ambiguous = (res.ambiguous ?? []).map(a => ({
          token: a.token,
          candidates: a.candidates ?? [],
        }));
        rememberPeople(matched);
        rememberPeople(ambiguous.flatMap(a => a.candidates));
        setPasteResult({
          matched,
          ambiguous,
          unmatched: res.unmatched ?? [],
          duplicateCount: res.duplicate_count ?? 0,
        });
        setPasteDisambiguate({});
      },
    );
  }

  function handleApplyPastePeople() {
    if (!pasteTarget || !pasteResult) return;
    const toAdd: ResolvedBatchPerson[] = [...pasteResult.matched];
    for (const amb of pasteResult.ambiguous) {
      const chosenId = pasteDisambiguate[amb.token];
      const chosen = amb.candidates.find(c => c.person_id === chosenId);
      if (chosen) toAdd.push(chosen);
    }
    if (!toAdd.length) {
      message.warning('暂无可加入的已匹配人员');
      return;
    }
    rememberPeople(toAdd);
    const targetForm = pasteTarget === 'cc' ? ccForm : ssForm;
    const existing: number[] = (targetForm.getFieldValue('person_ids') ?? []).map(Number);
    const merged: number[] = [...existing];
    const seen = new Set<number>(existing);
    for (const p of toAdd) {
      if (!seen.has(p.person_id)) {
        seen.add(p.person_id);
        merged.push(p.person_id);
      }
    }
    if (merged.length > 100) {
      message.warning('单次最多选择 100 人，已自动截取前 100 人');
    }
    const nextIds = merged.slice(0, 100);
    targetForm.setFieldValue('person_ids', nextIds);
    if (pasteTarget === 'cc') {
      clearCcStaleState();
    } else {
      setSsBatchResult(null);
    }
    message.success(`已加入 ${nextIds.length - existing.length} 名人员（当前共 ${nextIds.length} 人）`);
    setPasteTarget(null);
  }

  // --- 3. 历史合同与纸质解除批量补录 ---
  const [bfForm] = Form.useForm<BackfillFormValues>();
  const bfTermType = Form.useWatch('term_type', bfForm);
  const bfCategory = Form.useWatch('contract_category', bfForm);
  const bfMut = useMutation();
  const [bfResult, setBfResult] = useState<HistoricalBackfillBatchOut | null>(null);
  const [bfPdfFile, setBfPdfFile] = useState<File | null>(null);
  const [bfPdfInputKey, setBfPdfInputKey] = useState(0);

  async function handleBackfillSubmit(values: BackfillFormValues) {
    const cleanEmpNo = values.employee_no?.trim() ?? '';
    if (!values.person_id && !cleanEmpNo) {
      message.warning('请先选择员工或填写员工编号');
      return;
    }
    let pdfBase64: string | null = null;
    let pdfFilename = '';
    if (bfPdfFile) {
      if (!bfPdfFile.name.toLowerCase().endsWith('.pdf')) {
        message.error('仅支持上传 PDF 格式的扫描件');
        return;
      }
      if (bfPdfFile.size > MAX_BACKFILL_PDF_BYTES) {
        message.error('PDF 扫描件大小不能超过 10MB');
        return;
      }
      try {
        pdfBase64 = await readFileAsBase64(bfPdfFile);
        pdfFilename = bfPdfFile.name;
      } catch (err) {
        message.error(err instanceof Error ? err.message : '读取 PDF 扫描件失败');
        return;
      }
    }
    await bfMut.run(
      () =>
        contractScenariosApi.batchBackfillHistorical({
          items: [
            {
              request_key: createUuid(),
              person_id: values.person_id ? Number(values.person_id) : null,
              employee_no: cleanEmpNo,
              company_id: values.company_id ? Number(values.company_id) : null,
              affiliation: '',
              contract_category: values.contract_category,
              contract_type: values.contract_type.trim(),
              contract_number: values.contract_number?.trim() ?? '',
              contract_form: '纸质扫描件',
              term_type: values.term_type,
              starts_on: values.starts_on
                ? dayjs.isDayjs(values.starts_on)
                  ? values.starts_on.format('YYYY-MM-DD')
                  : values.starts_on
                : null,
              ends_on:
                values.term_type === 'open_ended'
                  ? null
                  : values.ends_on
                    ? dayjs.isDayjs(values.ends_on)
                      ? values.ends_on.format('YYYY-MM-DD')
                      : values.ends_on
                    : null,
              signed_at: values.signed_at
                ? dayjs.isDayjs(values.signed_at)
                  ? values.signed_at.format('YYYY-MM-DD')
                  : values.signed_at
                : null,
              terminates_contract_id: values.terminates_contract_id
                ? Number(values.terminates_contract_id)
                : null,
              termination_effective_on: values.termination_effective_on
                ? dayjs.isDayjs(values.termination_effective_on)
                  ? values.termination_effective_on.format('YYYY-MM-DD')
                  : values.termination_effective_on
                : null,
              pdf_base64: pdfBase64,
              pdf_filename: pdfFilename,
              reason: values.reason.trim(),
            },
          ],
        }),
      res => {
        setBfResult(res);
        if (
          res.error_count === 0 ||
          res.bound_count > 0 ||
          res.pending_review_count > 0
        ) {
          bfForm.resetFields();
          setBfPdfFile(null);
          setBfPdfInputKey(k => k + 1);
          setBfContracts([]);
        }
        const summaryText = `补录完成：绑定 ${res.bound_count}、待核对 ${res.pending_review_count}、去重 ${res.duplicate_count}、异常 ${res.error_count}`;
        if (res.error_count === 0) {
          message.success(summaryText);
        } else if (
          res.bound_count > 0 ||
          res.pending_review_count > 0 ||
          res.duplicate_count > 0
        ) {
          message.warning(summaryText);
        } else {
          message.error(res.results?.[0]?.message || summaryText);
        }
        missingState.reload();
      },
    );
  }

  // --- 4. 应签在职缺主合同提醒 ---
  const [missingSearch, setMissingSearch] = useState('');
  const [submittedMissingSearch, setSubmittedMissingSearch] = useState('');
  const [missingPage, setMissingPage] = useState(1);
  const loadMissing = useCallback(
    (signal: AbortSignal) =>
      contractScenariosApi.listMissingMainContracts(
        { search: submittedMissingSearch, offset: (missingPage - 1) * 20, limit: 20 },
        signal,
      ),
    [submittedMissingSearch, missingPage],
  );
  const missingState = useResource(loadMissing, { refreshOnPermissionsChanged: true });

  const ssColumns: ColumnsType<SocialSecurityConfirmation> = [
    { title: '员工姓名', dataIndex: 'person_name', width: 110 },
    { title: '员工编号', dataIndex: 'employee_no', width: 120, render: v => v || '—' },
    { title: '甲方公司', dataIndex: 'company_name', width: 180 },
    {
      title: '劳动关系阶段',
      dataIndex: 'labor_relation_stage',
      width: 120,
      render: v => (v === 'ESTABLISHED' ? '已建立劳动关系' : '拟建立劳动关系'),
    },
    {
      title: '专项原因',
      width: 220,
      render: (_, row) =>
        row.reason_code === 'OTHER'
          ? `${row.reason_label}：${row.other_reason_detail}`
          : row.reason_label,
    },
    { title: '资料提交期限', dataIndex: 'material_deadline', width: 130 },
    {
      title: '操作',
      fixed: 'right',
      width: 96,
      render: (_, row) => (
        <Button
          type="link"
          size="small"
          style={{ padding: 0 }}
          onClick={() => setSsDetailRow(row)}
        >
          查看详情
        </Button>
      ),
    },
  ];

  const missingColumns: ColumnsType<MissingMainContractPerson> = [
    { title: '姓名', dataIndex: 'name', width: 110 },
    { title: '员工编号', dataIndex: 'employee_no', width: 130, render: v => v || '—' },
    {
      title: '用工类型',
      dataIndex: 'employment_type',
      width: 130,
      render: (v: string) => formatEmploymentType(v),
    },
    { title: '所属公司', dataIndex: 'company_name', width: 180, render: v => v || '—' },
    { title: '所属部门', dataIndex: 'department_name', width: 150, render: v => v || '—' },
    { title: '入职日期', dataIndex: 'hire_date', width: 120, render: v => v || '—' },
    { title: '提醒说明', dataIndex: 'reason', width: 260 },
  ];

  const backfillResultColumns: ColumnsType<HistoricalBackfillResultRow> = [
    { title: '行号', dataIndex: 'index', width: 70, render: (v: number) => v + 1 },
    {
      title: '人员 / 员工编号',
      width: 150,
      render: (_, row) =>
        row.employee_no || (row.person_id ? `员工 #${row.person_id}` : '未匹配'),
    },
    {
      title: '处理结果',
      dataIndex: 'outcome',
      width: 110,
      render: (val: string) => {
        const meta = BACKFILL_OUTCOME_META[val] ?? { label: val, color: 'default' };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    {
      title: '合同 ID',
      dataIndex: 'contract_id',
      width: 100,
      render: (v: number | null | undefined) => (v ? `#${v}` : '—'),
    },
    {
      title: '待核对',
      dataIndex: 'pending_review',
      width: 90,
      render: (v: boolean | undefined) =>
        v ? <Tag color="warning">待核对</Tag> : <Typography.Text type="secondary">否</Typography.Text>,
    },
    { title: '明细说明', dataIndex: 'message', width: 280 },
  ];

  function renderCrossCompanyDocCard(
    title: string,
    doc: CrossCompanyDocPlan,
    overrides: Record<string, string>,
    onChangeOverride: (fieldName: string, value: string) => void,
  ) {
    const missingFields = doc.missing_fields ?? [];
    const extraEditableKeys = Object.keys(overrides).filter(k => !missingFields.includes(k));
    const fieldsToEdit = [...missingFields, ...extraEditableKeys];
    return (
      <Card
        size="small"
        title={title}
        extra={
          doc.blocked ? <Tag color="error">已阻断</Tag> : <Tag color="success">可发起</Tag>
        }
      >
        <Descriptions size="small" column={1}>
          <Descriptions.Item label="签约主体">{doc.company_name || '—'}</Descriptions.Item>
          <Descriptions.Item label="模板与版本">
            {doc.template_name
              ? `${doc.template_name}${doc.template_version_no ? `（v${doc.template_version_no}）` : ''}`
              : '未选择有效模板'}
          </Descriptions.Item>
          <Descriptions.Item label="缺失字段">
            {missingFields.length ? missingFields.join('、') : '无'}
          </Descriptions.Item>
          <Descriptions.Item label="阻断原因">
            {(doc.blockers ?? []).length ? (
              <Typography.Text type="danger">{(doc.blockers ?? []).join('；')}</Typography.Text>
            ) : (
              '无'
            )}
          </Descriptions.Item>
        </Descriptions>
        {fieldsToEdit.length > 0 && (
          <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
            <Typography.Text strong>请补填以下缺失字段后点击「核对解除协议与新合同信息」：</Typography.Text>
            {fieldsToEdit.map(fieldName => (
              <div key={fieldName} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <Typography.Text style={{ fontSize: 12 }}>{fieldName}</Typography.Text>
                <Input
                  aria-label={`${title}-${fieldName}`}
                  placeholder={`请填写「${fieldName}」`}
                  value={overrides[fieldName] ?? ''}
                  disabled={!canDispatch || ccPreflightMut.pending || ccDispatchMut.pending}
                  onChange={e => onChangeOverride(fieldName, e.target.value)}
                />
              </div>
            ))}
          </div>
        )}
      </Card>
    );
  }

  const ccPreflightColumns: ColumnsType<CrossCompanyResignBatchPreflightItem> = [
    {
      title: '员工',
      width: 170,
      render: (_, row) => (
        <div>
          <Typography.Text strong>{row.person_name || `员工 #${row.person_id}`}</Typography.Text>
          {row.employee_no && (
            <div style={{ fontSize: 12, color: 'rgba(0,0,0,0.45)' }}>{row.employee_no}</div>
          )}
        </div>
      ),
    },
    {
      title: '原主合同（公司 A）',
      width: 300,
      render: (_, row) => {
        const avail = row.available_main_contracts ?? [];
        if (avail.length > 1) {
          return (
            <Select
              size="small"
              style={{ width: '100%', minWidth: 240 }}
              aria-label={`指定原主合同-${row.person_name || row.person_id}`}
              placeholder="存在多份有效主合同，请指定原主合同"
              value={
                ccPerPersonOverrides[row.person_id]?.original_contract_id ??
                row.original_contract_id ??
                undefined
              }
              disabled={!canDispatch || ccPreflightMut.pending || ccDispatchMut.pending}
              options={avail.map(c => ({ value: c.id, label: c.label }))}
              onChange={val => {
                const nextMap: Record<number, CrossCompanyPersonOverrideState> = {
                  ...ccPerPersonOverrides,
                  [row.person_id]: {
                    termination_field_overrides:
                      ccPerPersonOverrides[row.person_id]?.termination_field_overrides ?? {},
                    new_contract_field_overrides:
                      ccPerPersonOverrides[row.person_id]?.new_contract_field_overrides ?? {},
                    original_contract_id: val,
                  },
                };
                setCcPerPersonOverrides(nextMap);
                void handleCcPreflight(nextMap);
              }}
            />
          );
        }
        if (row.original_contract_label) {
          return <span>{row.original_contract_label}</span>;
        }
        return <Typography.Text type="danger">未找到有效原主合同</Typography.Text>;
      },
    },
    {
      title: '原公司 A → 新公司 B',
      width: 240,
      render: (_, row) =>
        `${row.termination_company_name || '—'} → ${row.new_company_name || '—'}`,
    },
    {
      title: '核对状态',
      dataIndex: 'ok',
      width: 110,
      render: (ok: boolean) =>
        ok ? <Tag color="success">可发起</Tag> : <Tag color="error">暂不可发起</Tag>,
    },
    {
      title: '核对说明 / 缺项',
      width: 280,
      render: (_, row) =>
        (row.blockers ?? []).length ? (
          <Typography.Text type="danger">{(row.blockers ?? []).join('；')}</Typography.Text>
        ) : (
          <Typography.Text type="secondary">已通过独立用章与字段核对</Typography.Text>
        ),
    },
  ];

  const ccResultColumns: ColumnsType<CrossCompanyResignBatchResultItem> = [
    {
      title: '员工',
      width: 160,
      render: (_, row) => `${row.person_name || `员工 #${row.person_id}`}${row.employee_no ? `（${row.employee_no}）` : ''}`,
    },
    { title: '换签组 ID', dataIndex: 'cross_company_resign_group_id', width: 220 },
    { title: '发送批次 ID', dataIndex: 'batch_id', width: 110, render: (v: number) => `#${v}` },
    {
      title: '原公司 A 解除协议 ID',
      dataIndex: 'termination_contract_id',
      width: 150,
      render: (v: number) => `#${v}`,
    },
    {
      title: '新公司 B 新合同 ID',
      dataIndex: 'new_contract_id',
      width: 140,
      render: (v: number) => `#${v}`,
    },
    {
      title: '状态',
      dataIndex: 'replayed',
      width: 120,
      render: (replayed: boolean | undefined) =>
        replayed ? <Tag color="blue">已提交（防重复）</Tag> : <Tag color="green">已分体提交</Tag>,
    },
  ];

  const ccSkippedColumns: ColumnsType<CrossCompanyResignBatchSkippedItem> = [
    {
      title: '员工',
      width: 180,
      render: (_, row) => `${row.person_name || `员工 #${row.person_id}`}${row.employee_no ? `（${row.employee_no}）` : ''}`,
    },
    { title: '跳过 / 失败原因', dataIndex: 'reason', width: 420 },
  ];

  const ssFailedColumns: ColumnsType<SocialSecurityConfirmationBatchFailedItem> = [
    {
      title: '员工',
      width: 180,
      render: (_, row) => `${row.person_name || `员工 #${row.person_id}`}${row.employee_no ? `（${row.employee_no}）` : ''}`,
    },
    {
      title: '失败原因',
      dataIndex: 'error_message',
      width: 420,
      render: (v: string) => <Typography.Text type="danger">{v}</Typography.Text>,
    },
  ];

  const ccCanSubmitDispatch = Boolean(
    canDispatch &&
      !ccPreflightMut.pending &&
      !ccOverridesDirty &&
      ccBatchPlan &&
      ccBatchPlan.sendable_count > 0 &&
      (ccBatchPlan.blocked_count === 0 || ccSkipBlocked),
  );

  const pasteReadyCount = pasteResult
    ? pasteResult.matched.length +
      pasteResult.ambiguous.filter(a => Boolean(pasteDisambiguate[a.token])).length
    : 0;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', minWidth: 0 }}>
      <Tabs
        type="card"
        items={[
          {
            key: 'cross-company',
            label: '跨公司换签双文书',
            children: (
              <Card size="small">
                <Alert
                  type="info"
                  showIcon
                  style={{ marginBottom: 12 }}
                  title="跨公司换签分体独立用章规则"
                  description="支持单人或最多 100 人批量配置；一次提交按每人生成独立换签组与两份独立法大大任务：原公司 A 解除协议（盖 A 公章）+ 新公司 B 新劳动合同（盖 B 公章），严禁共用公章或回退母公司公章。"
                />
                {ccPreflightMut.error && (
                  <Alert
                    type="error"
                    showIcon
                    style={{ marginBottom: 12 }}
                    title={ccPreflightMut.error.message}
                  />
                )}
                {ccDispatchMut.error && (
                  <Alert
                    type="error"
                    showIcon
                    style={{ marginBottom: 12 }}
                    title={ccDispatchMut.error.message}
                  />
                )}
                <Form
                  form={ccForm}
                  layout="vertical"
                  disabled={!canDispatch || ccPreflightMut.pending || ccDispatchMut.pending}
                  initialValues={{ person_ids: [] }}
                  onValuesChange={changed => {
                    clearCcStaleState();
                    if ('person_ids' in changed) {
                      const nextSet = new Set<number>(
                        ((changed.person_ids as number[] | undefined) ?? []).map(Number),
                      );
                      setCcPerPersonOverrides(prev => {
                        const pruned: Record<number, CrossCompanyPersonOverrideState> = {};
                        for (const [k, v] of Object.entries(prev)) {
                          const numKey = Number(k);
                          if (nextSet.has(numKey)) pruned[numKey] = v;
                        }
                        return pruned;
                      });
                    }
                  }}
                >
                  <Row gutter={12}>
                    <Col xs={24} md={16}>
                      <Form.Item
                        label={
                          <Space size={8} wrap>
                            <span>选择员工（支持多选，1–100 人）</span>
                            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                              已选 {ccSelectedPersonIds.length} 人
                            </Typography.Text>
                            {ccSelectedPersonIds.length > 0 && (
                              <Button
                                type="link"
                                size="small"
                                style={{ padding: 0, height: 'auto' }}
                                disabled={
                                  !canDispatch || ccPreflightMut.pending || ccDispatchMut.pending
                                }
                                onClick={() => {
                                  ccForm.setFieldValue('person_ids', []);
                                  setCcPerPersonOverrides({});
                                  clearCcStaleState();
                                }}
                              >
                                清空
                              </Button>
                            )}
                            <Button
                              size="small"
                              disabled={
                                !canDispatch || ccPreflightMut.pending || ccDispatchMut.pending
                              }
                              onClick={() => openPasteModal('cc')}
                            >
                              粘贴姓名 / 工号批量添加
                            </Button>
                          </Space>
                        }
                        name="person_ids"
                        rules={[
                          {
                            required: true,
                            type: 'array',
                            min: 1,
                            message: '请至少选择 1 名员工',
                          },
                          {
                            type: 'array',
                            max: 100,
                            message: '单次批量跨公司换签最多支持 100 人',
                          },
                        ]}
                      >
                        <Select
                          mode="multiple"
                          aria-label="换签选择员工"
                          showSearch
                          allowClear
                          maxTagCount="responsive"
                          filterOption={false}
                          loading={personSearching}
                          placeholder="输入姓名或工号搜索并多选员工，或点击上方「粘贴姓名 / 工号批量添加」"
                          onSearch={q => void searchPeople(q)}
                          options={personSelectOptions}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={8}>
                      <Form.Item label="原签约公司 A（可选限定）" name="source_company_id">
                        <Select
                          aria-label="原签约公司 A"
                          allowClear
                          placeholder="不限（自动按每人当前有效主合同反查）"
                          options={companies.map(c => ({ value: c.id, label: c.name }))}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item
                        label="新合同甲方公司（公司 B）"
                        name="new_company_id"
                        rules={[{ required: true, message: '请选择新合同甲方公司' }]}
                      >
                        <Select
                          placeholder="选择新合同甲方公司 B"
                          options={companies.map(c => ({ value: c.id, label: c.name }))}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item
                        label="新合同生效日（旧约于前一日止）"
                        name="new_starts_on"
                        rules={[{ required: true, message: '请选择新合同生效日' }]}
                      >
                        <DatePicker style={{ width: '100%' }} />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item
                        label="解除协议模板（公司 A）"
                        name="termination_template_id"
                        rules={[{ required: true, message: '请选择解除协议模板' }]}
                      >
                        <Select
                          placeholder="选择解除协议模板"
                          options={templates.map(t => ({
                            value: t.id,
                            label: `${t.name}（${t.contract_type}）`,
                          }))}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item
                        label="新劳动合同模板（公司 B）"
                        name="new_contract_template_id"
                        rules={[{ required: true, message: '请选择新劳动合同模板' }]}
                      >
                        <Select
                          placeholder="选择新劳动合同模板"
                          options={templates.map(t => ({
                            value: t.id,
                            label: `${t.name}（${t.contract_type}）`,
                          }))}
                        />
                      </Form.Item>
                    </Col>
                  </Row>
                  <Space wrap>
                    <Button
                      loading={ccPreflightMut.pending}
                      disabled={!canDispatch || ccDispatchMut.pending}
                      onClick={() => void handleCcPreflight()}
                    >
                      核对解除协议与新合同信息
                    </Button>
                    <Button
                      type="primary"
                      loading={ccDispatchMut.pending}
                      disabled={!ccCanSubmitDispatch}
                      onClick={() => void handleCcDispatch()}
                    >
                      {ccBatchPlan && ccBatchPlan.sendable_count > 0
                        ? `确认批量发起跨公司双文书（${ccBatchPlan.sendable_count} 人）`
                        : '确认批量发起跨公司双文书'}
                    </Button>
                  </Space>
                </Form>
                {ccBatchPlan && (
                  <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 12 }}>
                    <Alert
                      type={
                        ccBatchPlan.blocked_count === 0
                          ? 'success'
                          : ccBatchPlan.sendable_count > 0
                            ? 'warning'
                            : 'error'
                      }
                      showIcon
                      title={`批量核对结果：共 ${ccBatchPlan.total_count} 人，可发起 ${ccBatchPlan.sendable_count} 人，暂不可发起 ${ccBatchPlan.blocked_count} 人`}
                      description={
                        ccOverridesDirty
                          ? '已修改行内补填字段，请重新点击「核对解除协议与新合同信息」完成校验后再发起。'
                          : ccBatchPlan.blocked_count === 0
                            ? '所有人员的解除协议（公司 A）与新劳动合同（公司 B）均已锁定独立电子签配置与公章。'
                            : '请展开异常行补填缺失字段或指定原主合同后重新核对，也可勾选下方选项跳过异常人员仅发起其余人员。'
                      }
                    />
                    {ccBatchPlan.blocked_count > 0 && ccBatchPlan.sendable_count > 0 && (
                      <Checkbox
                        checked={ccSkipBlocked}
                        disabled={ccPreflightMut.pending || ccDispatchMut.pending}
                        onChange={e => setCcSkipBlocked(e.target.checked)}
                      >
                        跳过暂不可发起人员（{ccBatchPlan.blocked_count} 人），仅发起其余{' '}
                        {ccBatchPlan.sendable_count} 人
                      </Checkbox>
                    )}
                    <Table<CrossCompanyResignBatchPreflightItem>
                      rowKey="person_id"
                      size="small"
                      bordered
                      pagination={false}
                      dataSource={ccBatchPlan.items ?? []}
                      columns={ccPreflightColumns}
                      scroll={{ x: 'max-content' }}
                      expandable={{
                        expandedRowKeys: ccExpandedRowKeys,
                        onExpandedRowsChange: keys =>
                          setCcExpandedRowKeys(keys.map(k => Number(k))),
                        rowExpandable: row =>
                          Boolean(row.termination_document || row.new_contract_document),
                        expandedRowRender: row => {
                          const pOv = ccPerPersonOverrides[row.person_id] ?? {
                            termination_field_overrides: {},
                            new_contract_field_overrides: {},
                          };
                          return (
                            <Row gutter={12}>
                              {row.termination_document && (
                                <Col xs={24} md={12}>
                                  {renderCrossCompanyDocCard(
                                    '文书一：原公司 A 解除协议',
                                    row.termination_document,
                                    pOv.termination_field_overrides,
                                    (fieldName, val) => {
                                      setCcPerPersonOverrides(prev => ({
                                        ...prev,
                                        [row.person_id]: {
                                          original_contract_id:
                                            prev[row.person_id]?.original_contract_id ??
                                            row.original_contract_id ??
                                            undefined,
                                          termination_field_overrides: {
                                            ...(prev[row.person_id]?.termination_field_overrides ??
                                              {}),
                                            [fieldName]: val,
                                          },
                                          new_contract_field_overrides:
                                            prev[row.person_id]?.new_contract_field_overrides ?? {},
                                        },
                                      }));
                                      setCcIdempotencyKey(null);
                                      setCcOverridesDirty(true);
                                    },
                                  )}
                                </Col>
                              )}
                              {row.new_contract_document && (
                                <Col xs={24} md={12}>
                                  {renderCrossCompanyDocCard(
                                    '文书二：新公司 B 新劳动合同',
                                    row.new_contract_document,
                                    pOv.new_contract_field_overrides,
                                    (fieldName, val) => {
                                      setCcPerPersonOverrides(prev => ({
                                        ...prev,
                                        [row.person_id]: {
                                          original_contract_id:
                                            prev[row.person_id]?.original_contract_id ??
                                            row.original_contract_id ??
                                            undefined,
                                          termination_field_overrides:
                                            prev[row.person_id]?.termination_field_overrides ?? {},
                                          new_contract_field_overrides: {
                                            ...(prev[row.person_id]?.new_contract_field_overrides ??
                                              {}),
                                            [fieldName]: val,
                                          },
                                        },
                                      }));
                                      setCcIdempotencyKey(null);
                                      setCcOverridesDirty(true);
                                    },
                                  )}
                                </Col>
                              )}
                            </Row>
                          );
                        },
                      }}
                    />
                  </div>
                )}
                {ccBatchDispatchResult && (
                  <Card
                    size="small"
                    style={{ marginTop: 12 }}
                    title="跨公司换签双文书发起结果"
                    extra={
                      <Space size={6}>
                        <Tag color="green">已发起 {ccBatchDispatchResult.dispatched_count} 人</Tag>
                        {ccBatchDispatchResult.skipped_count > 0 && (
                          <Tag color="warning">跳过 {ccBatchDispatchResult.skipped_count} 人</Tag>
                        )}
                        {ccBatchDispatchResult.failed_count > 0 && (
                          <Tag color="error">失败 {ccBatchDispatchResult.failed_count} 人</Tag>
                        )}
                      </Space>
                    }
                  >
                    <Table<CrossCompanyResignBatchResultItem>
                      rowKey={row => `${row.person_id}-${row.batch_id}`}
                      size="small"
                      bordered
                      pagination={false}
                      dataSource={ccBatchDispatchResult.results ?? []}
                      columns={ccResultColumns}
                      scroll={{ x: 'max-content' }}
                    />
                    {(ccBatchDispatchResult.skipped_items ?? []).length > 0 && (
                      <div style={{ marginTop: 12 }}>
                        <Typography.Text strong>已跳过 / 失败人员明细</Typography.Text>
                        <Table<CrossCompanyResignBatchSkippedItem>
                          rowKey="person_id"
                          size="small"
                          bordered
                          style={{ marginTop: 6 }}
                          pagination={false}
                          dataSource={ccBatchDispatchResult.skipped_items ?? []}
                          columns={ccSkippedColumns}
                          scroll={{ x: 'max-content' }}
                        />
                      </div>
                    )}
                  </Card>
                )}
              </Card>
            ),
          },
          {
            key: 'social-security',
            label: '社保专项确认书',
            children: (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
                <Card size="small" title="登记社保专项确认书留档（仅记留档台账，不触发法大大电子签）">
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 12 }}
                    title="本功能用于在人事台账中批量或单人登记并归档社保专项确认书记录（绝不随入职自动签发，亦不自动向法大大发起线上电子签署）。"
                  />
                  {ssCreateMut.error && (
                    <Alert
                      type="error"
                      showIcon
                      style={{ marginBottom: 12 }}
                      title={ssCreateMut.error.message}
                    />
                  )}
                  <Form
                    key={ssFormKey}
                    form={ssForm}
                    layout="vertical"
                    disabled={!canDispatch || ssCreateMut.pending}
                    initialValues={{
                      person_ids: [],
                      company_id: undefined,
                      labor_relation_stage: 'ESTABLISHED',
                      reason_code: 'PRIOR_EMPLOYER_NOT_STOPPED',
                      other_reason_detail: '',
                      material_deadline: undefined,
                      template_id: undefined,
                      note: '',
                    }}
                    onFinish={handleSsSubmit}
                  >
                    <Row gutter={12}>
                      <Col xs={24} md={12}>
                        <Form.Item
                          label={
                            <Space size={8} wrap>
                              <span>选择员工（支持多选，1–100 人）</span>
                              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                                已选 {ssSelectedPersonIds.length} 人
                              </Typography.Text>
                              {ssSelectedPersonIds.length > 0 && (
                                <Button
                                  type="link"
                                  size="small"
                                  style={{ padding: 0, height: 'auto' }}
                                  disabled={!canDispatch || ssCreateMut.pending}
                                  onClick={() => {
                                    ssForm.setFieldValue('person_ids', []);
                                    setSsBatchResult(null);
                                  }}
                                >
                                  清空
                                </Button>
                              )}
                              <Button
                                size="small"
                                disabled={!canDispatch || ssCreateMut.pending}
                                onClick={() => openPasteModal('ss')}
                              >
                                粘贴姓名 / 工号批量添加
                              </Button>
                            </Space>
                          }
                          name="person_ids"
                          rules={[
                            {
                              required: true,
                              type: 'array',
                              min: 1,
                              message: '请搜索并选择员工',
                            },
                            {
                              type: 'array',
                              max: 100,
                              message: '单次批量登记最多支持 100 人',
                            },
                          ]}
                        >
                          <Select
                            mode="multiple"
                            aria-label="社保确认书选择员工"
                            showSearch
                            allowClear
                            maxTagCount="responsive"
                            filterOption={false}
                            loading={personSearching}
                            placeholder="输入姓名或工号搜索并多选员工"
                            onSearch={q => void searchPeople(q)}
                            options={personSelectOptions}
                          />
                        </Form.Item>
                      </Col>
                      <Col xs={24} md={6}>
                        <Form.Item
                          label="劳动关系阶段"
                          name="labor_relation_stage"
                          rules={[{ required: true }]}
                        >
                          <Select
                            options={[
                              { value: 'ESTABLISHED', label: '已建立劳动关系' },
                              { value: 'PLANNED', label: '拟建立劳动关系' },
                            ]}
                          />
                        </Form.Item>
                      </Col>
                      <Col xs={24} md={6}>
                        <Form.Item label="甲方公司（已建立时按主合同核对）" name="company_id">
                          <Select
                            allowClear
                            placeholder="自动按有效主合同核对或指定"
                            options={companies.map(c => ({ value: c.id, label: c.name }))}
                          />
                        </Form.Item>
                      </Col>
                      <Col xs={24} md={6}>
                        <Form.Item
                          label="资料提交期限"
                          name="material_deadline"
                          rules={[{ required: true, message: '请选择资料提交期限' }]}
                        >
                          <DatePicker style={{ width: '100%' }} />
                        </Form.Item>
                      </Col>
                      <Col xs={24} md={8}>
                        <Form.Item label="专项原因" name="reason_code" rules={[{ required: true }]}>
                          <Select
                            aria-label="社保专项原因"
                            options={[
                              { value: 'PRIOR_EMPLOYER_NOT_STOPPED', label: '原单位未停保' },
                              {
                                value: 'FLEXIBLE_EMPLOYMENT_TRANSITION',
                                label: '灵活就业停保衔接中',
                              },
                              { value: 'CROSS_REGION_TRANSFER', label: '跨地区转移办理中' },
                              { value: 'OTHER', label: '其他原因（须手填说明）' },
                            ]}
                          />
                        </Form.Item>
                      </Col>
                      {ssReasonCode === 'OTHER' && (
                        <Col xs={24} md={10}>
                          <Form.Item
                            label="其他原因具体说明"
                            name="other_reason_detail"
                            rules={[
                              {
                                required: true,
                                whitespace: true,
                                message: '选择「其他原因」时必须填写具体说明',
                              },
                            ]}
                          >
                            <Input
                              aria-label="其他原因具体说明"
                              maxLength={500}
                              placeholder="请说明暂缓或衔接参保的客观原因与处理进展"
                            />
                          </Form.Item>
                        </Col>
                      )}
                      <Col xs={24} md={8}>
                        <Form.Item label="确认书模板（可选）" name="template_id">
                          <Select
                            allowClear
                            placeholder="可选：绑定已发布专项确认书模板"
                            options={templates.map(t => ({
                              value: t.id,
                              label: `${t.name}（${t.contract_type}）`,
                            }))}
                          />
                        </Form.Item>
                      </Col>
                      <Col xs={24} md={16}>
                        <Form.Item label="备注说明（可选）" name="note">
                          <Input.TextArea
                            rows={2}
                            maxLength={500}
                            placeholder="补充沟通进展或资料补齐约定"
                          />
                        </Form.Item>
                      </Col>
                    </Row>
                    <Button
                      type="primary"
                      htmlType="submit"
                      loading={ssCreateMut.pending}
                      disabled={!canDispatch}
                    >
                      {ssSelectedPersonIds.length > 1
                        ? `批量登记留档（${ssSelectedPersonIds.length} 人）`
                        : '登记留档确认书'}
                    </Button>
                  </Form>
                  {ssBatchResult && ssBatchResult.failed_count > 0 && (
                    <Card
                      size="small"
                      style={{ marginTop: 12 }}
                      title="社保专项确认书批量登记结果"
                      extra={
                        <Space size={6}>
                          <Tag color="green">成功 {ssBatchResult.succeeded_count} 人</Tag>
                          <Tag color="error">失败 {ssBatchResult.failed_count} 人</Tag>
                        </Space>
                      }
                    >
                      <Alert
                        type="warning"
                        showIcon
                        style={{ marginBottom: 8 }}
                        title={`共提交 ${ssBatchResult.total_count} 人：成功登记 ${ssBatchResult.succeeded_count} 人，失败 ${ssBatchResult.failed_count} 人（已仅保留失败人员在上方选择框中，修正后可直接重试）。`}
                      />
                      <Table<SocialSecurityConfirmationBatchFailedItem>
                        rowKey="person_id"
                        size="small"
                        bordered
                        pagination={false}
                        dataSource={ssBatchResult.failed_items ?? []}
                        columns={ssFailedColumns}
                        scroll={{ x: 'max-content' }}
                      />
                    </Card>
                  )}
                </Card>

                <Card size="small" title="已登记留档社保专项确认书台账">
                  {ssListState.error ? (
                    <ResourceState error={ssListState.error} reload={ssListState.reload} />
                  ) : (
                    <>
                      <Table<SocialSecurityConfirmation>
                        rowKey="contract_id"
                        size="small"
                        bordered
                        loading={ssListState.loading}
                        dataSource={ssListState.data?.items ?? []}
                        columns={ssColumns}
                        scroll={{ x: 'max-content' }}
                        pagination={false}
                      />
                      <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
                        <Pagination
                          current={ssPage}
                          pageSize={20}
                          total={ssListState.data?.total ?? 0}
                          showSizeChanger={false}
                          onChange={setSsPage}
                        />
                      </div>
                    </>
                  )}
                </Card>
              </div>
            ),
          },
          {
            key: 'historical-backfill',
            label: '纸质扫描与历史补录',
            children: (
              <Card size="small">
                <Alert
                  type="info"
                  showIcon
                  style={{ marginBottom: 12 }}
                  title="历史合同、无固定期限与纸质解除协议补录"
                  description="支持按员工编号补录历史主合同、无固定期限合同（绝不强造到期日）及纸质解除协议扫描件；缺失关键依据将自动落库为「待核对」状态。"
                />
                {bfMut.error && (
                  <Alert
                    type="error"
                    showIcon
                    style={{ marginBottom: 12 }}
                    title={bfMut.error.message}
                  />
                )}
                <Form
                  form={bfForm}
                  layout="vertical"
                  disabled={!canBackfill || bfMut.pending}
                  initialValues={{
                    contract_category: 'MAIN',
                    contract_type: '劳动合同',
                    term_type: 'fixed',
                  }}
                  onFinish={handleBackfillSubmit}
                >
                  <Row gutter={12}>
                    <Col xs={24} md={6}>
                      <Form.Item label="选择员工（推荐）" name="person_id">
                        <Select
                          aria-label="补录选择员工"
                          allowClear
                          showSearch
                          filterOption={false}
                          loading={personSearching}
                          placeholder="输入姓名或工号搜索员工"
                          onSearch={q => void searchPeople(q)}
                          onChange={val => {
                            bfForm.setFieldValue('terminates_contract_id', undefined);
                            const picked = personOptions.find(p => p.person_id === val);
                            bfForm.setFieldValue('employee_no', picked?.employee_no ?? '');
                            void loadBfPersonContracts(val);
                          }}
                          options={personSelectOptions}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item
                        label="员工编号（未选员工时必填）"
                        name="employee_no"
                        dependencies={['person_id']}
                        rules={[
                          {
                            validator: (_, val) => {
                              const pid = bfForm.getFieldValue('person_id');
                              if (!pid && !String(val ?? '').trim()) {
                                return Promise.reject(new Error('请先选择员工或填写员工编号'));
                              }
                              return Promise.resolve();
                            },
                          },
                        ]}
                      >
                        <Input placeholder="例如 MCE00001234" />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item label="合同分类" name="contract_category">
                        <Select
                          options={[
                            { value: 'MAIN', label: '主合同' },
                            { value: 'AUXILIARY', label: '附属协议（保密/竞业）' },
                            { value: 'TERMINATION', label: '纸质解除协议' },
                            { value: 'SPECIAL_CONFIRMATION', label: '专项确认书' },
                          ]}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item
                        label="合同类型名称"
                        name="contract_type"
                        rules={[{ required: true, message: '请输入合同类型' }]}
                      >
                        <Input />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item label="签约主体公司" name="company_id">
                        <Select
                          allowClear
                          placeholder="缺少将记为待核对"
                          options={companies.map(c => ({ value: c.id, label: c.name }))}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item label="合同编号" name="contract_number">
                        <Input placeholder="例如 HT-2019-001（有则填写）" />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item label="期限类型" name="term_type">
                        <Select
                          options={[
                            { value: 'fixed', label: '固定期限' },
                            { value: 'open_ended', label: '无固定期限（不填截止日）' },
                          ]}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={6}>
                      <Form.Item label="开始日期" name="starts_on">
                        <DatePicker style={{ width: '100%' }} />
                      </Form.Item>
                    </Col>
                    {bfTermType !== 'open_ended' && (
                      <Col xs={24} md={6}>
                        <Form.Item label="截止日期" name="ends_on">
                          <DatePicker style={{ width: '100%' }} />
                        </Form.Item>
                      </Col>
                    )}
                    <Col xs={24} md={6}>
                      <Form.Item
                        label="实际签署日期"
                        name="signed_at"
                        rules={[{ required: true, message: '请选择实际签署日期' }]}
                      >
                        <DatePicker style={{ width: '100%' }} placeholder="选择实际签署日期" />
                      </Form.Item>
                    </Col>
                    {bfCategory === 'TERMINATION' && (
                      <>
                        <Col xs={24} md={6}>
                          <Form.Item label="关联原主合同" name="terminates_contract_id">
                            <Select
                              aria-label="补录关联原主合同"
                              allowClear
                              showSearch
                              optionFilterProp="label"
                              loading={bfContractsLoading}
                              placeholder="先选择员工后下拉选择原主合同"
                              options={bfContracts.map(c => ({
                                value: c.id,
                                label: c.label,
                              }))}
                            />
                          </Form.Item>
                        </Col>
                        <Col xs={24} md={6}>
                          <Form.Item label="实际终止生效日" name="termination_effective_on">
                            <DatePicker style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                      </>
                    )}
                    <Col xs={24} md={6}>
                      <Form.Item label="合同 PDF 扫描件（可选，最大 10MB）">
                        <FileUploadButton
                          key={bfPdfInputKey}
                          ariaLabel="上传历史合同PDF扫描件"
                          accept=".pdf,application/pdf"
                          fileName={bfPdfFile?.name}
                          placeholder="支持 PDF，最大 10MB"
                          onClear={() => setBfPdfFile(null)}
                          onFileChange={picked => setBfPdfFile(picked ?? null)}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={12}>
                      <Form.Item
                        label="补录来源依据"
                        name="reason"
                        rules={[{ required: true, whitespace: true, message: '请填写补录来源依据' }]}
                      >
                        <Input
                          maxLength={200}
                          placeholder="例如 纸质合同原件核验，HR 已比对扫描件"
                        />
                      </Form.Item>
                    </Col>
                  </Row>
                  <Button
                    type="primary"
                    htmlType="submit"
                    loading={bfMut.pending}
                    disabled={!canBackfill}
                  >
                    提交补录
                  </Button>
                </Form>
                {bfResult && (
                  <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <Alert
                      type={
                        bfResult.error_count > 0
                          ? 'warning'
                          : bfResult.pending_review_count > 0
                            ? 'info'
                            : 'success'
                      }
                      showIcon
                      title={`本次补录结果：绑定 ${bfResult.bound_count}、待核对 ${bfResult.pending_review_count}、已存在（自动跳过） ${bfResult.duplicate_count}、异常 ${bfResult.error_count}`}
                    />
                    {(bfResult.results ?? []).length > 0 && (
                      <Table<HistoricalBackfillResultRow>
                        rowKey="index"
                        size="small"
                        bordered
                        pagination={false}
                        scroll={{ x: 'max-content' }}
                        dataSource={bfResult.results ?? []}
                        columns={backfillResultColumns}
                      />
                    )}
                  </div>
                )}
              </Card>
            ),
          },
          {
            key: 'missing-main',
            label: '应签缺主合同提醒',
            children: (
              <Card size="small">
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    gap: 8,
                    justifyContent: 'space-between',
                    marginBottom: 12,
                  }}
                >
                  <Input.Search
                    aria-label="搜索缺主合同员工"
                    placeholder="姓名或员工编号"
                    style={{ width: 240 }}
                    value={missingSearch}
                    onChange={e => setMissingSearch(e.target.value)}
                    onSearch={val => {
                      setMissingPage(1);
                      setSubmittedMissingSearch(val.trim());
                    }}
                    allowClear
                  />
                  <Button onClick={() => missingState.reload()}>刷新</Button>
                </div>
                {missingState.error ? (
                  <ResourceState error={missingState.error} reload={missingState.reload} />
                ) : (
                  <>
                    <Table<MissingMainContractPerson>
                      rowKey="person_id"
                      size="small"
                      bordered
                      loading={missingState.loading}
                      dataSource={missingState.data?.items ?? []}
                      columns={missingColumns}
                      scroll={{ x: 'max-content' }}
                      pagination={false}
                    />
                    <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
                      <Pagination
                        current={missingPage}
                        pageSize={20}
                        total={missingState.data?.total ?? 0}
                        showSizeChanger={false}
                        onChange={setMissingPage}
                      />
                    </div>
                  </>
                )}
              </Card>
            ),
          },
        ]}
      />

      <Modal
        open={pasteTarget !== null}
        title="粘贴姓名 / 工号批量添加"
        width={620}
        onCancel={() => {
          if (!pasteResolveMut.pending) setPasteTarget(null);
        }}
        footer={
          <Space>
            <Button
              disabled={pasteResolveMut.pending}
              onClick={() => setPasteTarget(null)}
            >
              取消
            </Button>
            <Button
              loading={pasteResolveMut.pending}
              onClick={() => void handleResolvePastePeople()}
            >
              识别名单
            </Button>
            <Button
              type="primary"
              disabled={!pasteResult || pasteReadyCount === 0}
              onClick={handleApplyPastePeople}
            >
              加入已选名单（{pasteReadyCount} 人）
            </Button>
          </Space>
        }
        destroyOnHidden
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <Typography.Text type="secondary">
            每行粘贴一个员工姓名或员工编号，支持直接从表格多行复制粘贴，系统自动匹配并去重。
          </Typography.Text>
          <Input.TextArea
            aria-label="粘贴员工姓名或工号列表"
            rows={6}
            value={pasteText}
            onChange={e => setPasteText(e.target.value)}
            placeholder={'示例：\nMCE00001001\n张三\n李四'}
          />
          {pasteResolveMut.error && (
            <Alert type="error" showIcon title={pasteResolveMut.error.message} />
          )}
          {pasteResult && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <Alert
                type={pasteResult.unmatched.length > 0 ? 'warning' : 'success'}
                showIcon
                title={`已识别匹配 ${pasteResult.matched.length} 人${pasteResult.ambiguous.length ? `，同名待确认 ${pasteResult.ambiguous.length} 项` : ''}${pasteResult.unmatched.length ? `，未匹配 ${pasteResult.unmatched.length} 项` : ''}${pasteResult.duplicateCount ? `（自动去重 ${pasteResult.duplicateCount} 条）` : ''}`}
              />
              {pasteResult.matched.length > 0 && (
                <div>
                  <Typography.Text strong style={{ fontSize: 12 }}>
                    已匹配人员：
                  </Typography.Text>
                  <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {pasteResult.matched.map(p => (
                      <Tag key={p.person_id} color="green">
                        {formatPersonLabel(p)}
                      </Tag>
                    ))}
                  </div>
                </div>
              )}
              {pasteResult.ambiguous.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <Typography.Text strong style={{ fontSize: 12 }}>
                    存在同名人员，请选择具体员工：
                  </Typography.Text>
                  {pasteResult.ambiguous.map(amb => (
                    <div
                      key={amb.token}
                      style={{ display: 'flex', alignItems: 'center', gap: 8 }}
                    >
                      <Tag color="gold">{amb.token}</Tag>
                      <Select
                        size="small"
                        style={{ flex: 1 }}
                        placeholder={`为「${amb.token}」选择唯一员工`}
                        value={pasteDisambiguate[amb.token]}
                        options={amb.candidates.map(c => ({
                          value: c.person_id,
                          label: formatPersonLabel(c),
                        }))}
                        onChange={val =>
                          setPasteDisambiguate(prev => ({ ...prev, [amb.token]: val }))
                        }
                      />
                    </div>
                  ))}
                </div>
              )}
              {pasteResult.unmatched.length > 0 && (
                <div>
                  <Typography.Text type="danger" strong style={{ fontSize: 12 }}>
                    未匹配条目（请核对姓名/工号或权限范围）：
                  </Typography.Text>
                  <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {pasteResult.unmatched.map(token => (
                      <Tag key={token} color="red">
                        {token}
                      </Tag>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </Modal>

      <Drawer
        open={Boolean(ssDetailRow)}
        title={ssDetailRow ? `社保专项确认书留档详情：${ssDetailRow.person_name}` : '社保专项确认书详情'}
        size={520}
        onClose={() => setSsDetailRow(null)}
        destroyOnHidden
      >
        {ssDetailRow && (
          <Descriptions size="small" bordered column={1}>
            <Descriptions.Item label="留档记录编号">#{ssDetailRow.contract_id}</Descriptions.Item>
            <Descriptions.Item label="员工姓名">{ssDetailRow.person_name}</Descriptions.Item>
            <Descriptions.Item label="员工编号">{ssDetailRow.employee_no || '—'}</Descriptions.Item>
            <Descriptions.Item label="甲方签约公司">{ssDetailRow.company_name || '—'}</Descriptions.Item>
            <Descriptions.Item label="劳动关系阶段">
              {ssDetailRow.labor_relation_stage === 'ESTABLISHED'
                ? '已建立劳动关系'
                : '拟建立劳动关系'}
            </Descriptions.Item>
            <Descriptions.Item label="专项原因">
              {ssDetailRow.reason_code === 'OTHER'
                ? `${ssDetailRow.reason_label}：${ssDetailRow.other_reason_detail}`
                : ssDetailRow.reason_label}
            </Descriptions.Item>
            <Descriptions.Item label="资料提交期限">{ssDetailRow.material_deadline}</Descriptions.Item>
            <Descriptions.Item label="登记时间">
              {formatDateTime(ssDetailRow.created_at)}
            </Descriptions.Item>
          </Descriptions>
        )}
      </Drawer>
    </div>
  );
}
