import { useCallback, useEffect, useRef, useState } from 'react';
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
  Pagination,
  Row,
  Select,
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
  type CrossCompanyResignDispatchOut,
  type CrossCompanyResignPreflightOut,
  type HistoricalBackfillBatchOut,
  type MissingMainContractPerson,
  type PersonScenarioContractItem,
  type SocialSecurityConfirmation,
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

interface CrossCompanyFormValues {
  person_id: number;
  original_contract_id: number;
  new_company_id: number;
  new_starts_on: string | Dayjs;
  termination_template_id: number;
  new_contract_template_id: number;
}

interface SocialSecurityFormValues {
  person_id: number;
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

  // 共用员工搜索下拉 + 按人加载合同列表（杜绝手填纯数字数据库主键 ID）
  const [personOptions, setPersonOptions] = useState<ResolvedBatchPerson[]>([]);
  const [personSearching, setPersonSearching] = useState(false);
  const personSearchSeqRef = useRef(0);
  const personSearchAbortRef = useRef<AbortController | null>(null);

  const [ccContracts, setCcContracts] = useState<PersonScenarioContractItem[]>([]);
  const [ccContractsLoading, setCcContractsLoading] = useState(false);
  const ccContractSeqRef = useRef(0);
  const ccContractAbortRef = useRef<AbortController | null>(null);

  const [bfContracts, setBfContracts] = useState<PersonScenarioContractItem[]>([]);
  const [bfContractsLoading, setBfContractsLoading] = useState(false);
  const bfContractSeqRef = useRef(0);
  const bfContractAbortRef = useRef<AbortController | null>(null);

  const searchPeople = useCallback(async (q: string) => {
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
      setPersonOptions(res.matched ?? []);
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
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    personSearchAbortRef.current = controller;
    const seq = ++personSearchSeqRef.current;
    void contractDispatchApi
      .resolvePeople({ query: '', page: 1, limit: 30 }, controller.signal)
      .then(res => {
        if (personSearchSeqRef.current !== seq || controller.signal.aborted) return;
        setPersonOptions(res.matched ?? []);
      })
      .catch(() => {
        // 初始列表加载失败时，用户仍可在输入框键入关键词重试搜索
      });
    return () => {
      personSearchSeqRef.current += 1;
      personSearchAbortRef.current?.abort();
      ccContractSeqRef.current += 1;
      ccContractAbortRef.current?.abort();
      bfContractSeqRef.current += 1;
      bfContractAbortRef.current?.abort();
    };
  }, []);

  async function loadCcPersonContracts(personId: number | undefined) {
    ccContractAbortRef.current?.abort();
    const seq = ++ccContractSeqRef.current;
    setCcContracts([]);
    if (!personId) {
      setCcContractsLoading(false);
      return;
    }
    const controller = new AbortController();
    ccContractAbortRef.current = controller;
    setCcContractsLoading(true);
    try {
      const res = await contractScenariosApi.listPersonContracts(personId, controller.signal);
      if (ccContractSeqRef.current !== seq || controller.signal.aborted) return;
      setCcContracts(res.items ?? []);
    } catch {
      if (ccContractSeqRef.current === seq) setCcContracts([]);
    } finally {
      if (ccContractSeqRef.current === seq) setCcContractsLoading(false);
    }
  }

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

  const personSelectOptions = personOptions.map(p => ({
    value: p.person_id,
    label: `${p.name}（${p.employee_no || '无工号'}${p.department_name ? ` · ${p.department_name}` : ''}）`,
  }));

  // --- 1. 跨公司换签双文书 ---
  const [ccForm] = Form.useForm<CrossCompanyFormValues>();
  const [ccPlan, setCcPlan] = useState<CrossCompanyResignPreflightOut | null>(null);
  const [ccTerminationOverrides, setCcTerminationOverrides] = useState<Record<string, string>>({});
  const [ccNewContractOverrides, setCcNewContractOverrides] = useState<Record<string, string>>({});
  const [ccIdempotencyKey, setCcIdempotencyKey] = useState<string | null>(null);
  const [ccDispatchResult, setCcDispatchResult] = useState<CrossCompanyResignDispatchOut | null>(
    null,
  );
  const ccPreflightMut = useMutation();
  const ccDispatchMut = useMutation();

  function buildNonEmptyOverrides(source: Record<string, string>): Record<string, string> {
    const out: Record<string, string> = {};
    for (const [k, v] of Object.entries(source)) {
      if (v.trim() !== '') out[k] = v.trim();
    }
    return out;
  }

  async function handleCcPreflight() {
    let values: CrossCompanyFormValues;
    try {
      values = await ccForm.validateFields();
    } catch {
      return;
    }
    setCcPlan(null);
    setCcIdempotencyKey(null);
    setCcDispatchResult(null);
    ccDispatchMut.reset();
    await ccPreflightMut.run(
      () =>
        contractScenariosApi.preflightCrossCompanyResign({
          person_id: Number(values.person_id),
          original_contract_id: Number(values.original_contract_id),
          new_company_id: Number(values.new_company_id),
          new_starts_on: dayjs.isDayjs(values.new_starts_on)
            ? values.new_starts_on.format('YYYY-MM-DD')
            : values.new_starts_on,
          termination_template_id: Number(values.termination_template_id),
          new_contract_template_id: Number(values.new_contract_template_id),
          termination_field_overrides: buildNonEmptyOverrides(ccTerminationOverrides),
          new_contract_field_overrides: buildNonEmptyOverrides(ccNewContractOverrides),
        }),
      res => {
        setCcPlan(res);
        setCcDispatchResult(null);
        setCcIdempotencyKey(res.ok ? `cc-resign-${createUuid()}` : null);
      },
    );
  }

  async function handleCcDispatch() {
    let values: CrossCompanyFormValues;
    try {
      values = await ccForm.validateFields();
    } catch {
      return;
    }
    const idempotencyKey = ccIdempotencyKey ?? `cc-resign-${createUuid()}`;
    if (!ccIdempotencyKey) {
      setCcIdempotencyKey(idempotencyKey);
    }
    await ccDispatchMut.run(
      () =>
        contractScenariosApi.dispatchCrossCompanyResign({
          idempotency_key: idempotencyKey,
          person_id: Number(values.person_id),
          original_contract_id: Number(values.original_contract_id),
          new_company_id: Number(values.new_company_id),
          new_starts_on: dayjs.isDayjs(values.new_starts_on)
            ? values.new_starts_on.format('YYYY-MM-DD')
            : values.new_starts_on,
          termination_template_id: Number(values.termination_template_id),
          new_contract_template_id: Number(values.new_contract_template_id),
          termination_field_overrides: buildNonEmptyOverrides(ccTerminationOverrides),
          new_contract_field_overrides: buildNonEmptyOverrides(ccNewContractOverrides),
        }),
      res => {
        message.success(
          `跨公司换签双文书已分体提交（批次 #${res.batch_id}：解除协议 #${res.termination_contract_id} + 新合同 #${res.new_contract_id}）`,
        );
        setCcDispatchResult(res);
        setCcPlan(null);
        setCcTerminationOverrides({});
        setCcNewContractOverrides({});
        setCcIdempotencyKey(null);
      },
    );
  }

  // --- 2. 社保专项确认书 ---
  const [ssForm] = Form.useForm<SocialSecurityFormValues>();
  const [ssFormKey, setSsFormKey] = useState(0);
  const ssReasonCode = Form.useWatch('reason_code', ssForm);
  const ssCreateMut = useMutation();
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

  async function handleSsSubmit(values: SocialSecurityFormValues) {
    await ssCreateMut.run(
      () =>
        contractScenariosApi.createSocialSecurityConfirmation({
          person_id: Number(values.person_id),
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
      () => {
        message.success('社保专项确认书已登记留档');
        ssForm.resetFields();
        ssForm.setFields([
          { name: 'person_id', value: undefined, errors: [] },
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
      },
    );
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
                  description="一次提交在同一换签组下生成两份独立文书与两个独立法大大任务：原公司 A 解除协议（盖 A 公章）+ 新公司 B 新劳动合同（盖 B 公章），严禁共用公章或回退母公司公章。"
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
                  onValuesChange={() => {
                    if (ccPlan !== null) setCcPlan(null);
                    if (ccIdempotencyKey !== null) setCcIdempotencyKey(null);
                    if (ccDispatchResult !== null) setCcDispatchResult(null);
                    ccPreflightMut.reset();
                    ccDispatchMut.reset();
                  }}
                >
                  <Row gutter={12}>
                    <Col xs={24} md={8}>
                      <Form.Item
                        label="选择员工"
                        name="person_id"
                        rules={[{ required: true, message: '请搜索并选择员工' }]}
                      >
                        <Select
                          aria-label="换签选择员工"
                          showSearch
                          filterOption={false}
                          loading={personSearching}
                          placeholder="输入姓名或工号搜索员工"
                          onSearch={q => void searchPeople(q)}
                          onChange={val => {
                            ccForm.setFieldValue('original_contract_id', undefined);
                            setCcTerminationOverrides({});
                            setCcNewContractOverrides({});
                            void loadCcPersonContracts(val);
                          }}
                          options={personSelectOptions}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={8}>
                      <Form.Item
                        label="原主合同（公司 A）"
                        name="original_contract_id"
                        rules={[{ required: true, message: '请选择原主合同' }]}
                      >
                        <Select
                          aria-label="选择原主合同"
                          showSearch
                          optionFilterProp="label"
                          loading={ccContractsLoading}
                          placeholder="先选择员工后，下拉选择原主合同"
                          options={ccContracts.map(c => ({
                            value: c.id,
                            label: c.label,
                          }))}
                        />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={8}>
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
                    <Col xs={24} md={8}>
                      <Form.Item
                        label="新合同生效日（旧约于前一日止）"
                        name="new_starts_on"
                        rules={[{ required: true, message: '请选择新合同生效日' }]}
                      >
                        <DatePicker style={{ width: '100%' }} />
                      </Form.Item>
                    </Col>
                    <Col xs={24} md={8}>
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
                    <Col xs={24} md={8}>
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
                  <div style={{ display: 'flex', gap: 8 }}>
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
                      disabled={!canDispatch || ccPreflightMut.pending || !ccPlan?.ok}
                      onClick={() => void handleCcDispatch()}
                    >
                      确认发起跨公司双文书
                    </Button>
                  </div>
                </Form>
                {ccPlan && (
                  <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 12 }}>
                    <Alert
                      type={ccPlan.ok ? 'success' : 'error'}
                      showIcon
                      title={
                        ccPlan.ok
                          ? `核对通过：解除协议（${ccPlan.termination_company_name}）+ 新合同（${ccPlan.new_company_name}）`
                          : '跨公司换签核对未通过'
                      }
                      description={
                        (ccPlan.blockers ?? []).length
                          ? (ccPlan.blockers ?? []).join('；')
                          : '两份文书已分别锁定公司 A 与公司 B 的独立电子签配置与公章。'
                      }
                    />
                    <Row gutter={12}>
                      <Col xs={24} md={12}>
                        {renderCrossCompanyDocCard(
                          '文书一：原公司 A 解除协议',
                          ccPlan.termination_document,
                          ccTerminationOverrides,
                          (fieldName, val) => {
                            setCcTerminationOverrides(prev => ({ ...prev, [fieldName]: val }));
                            setCcIdempotencyKey(null);
                          },
                        )}
                      </Col>
                      <Col xs={24} md={12}>
                        {renderCrossCompanyDocCard(
                          '文书二：新公司 B 新劳动合同',
                          ccPlan.new_contract_document,
                          ccNewContractOverrides,
                          (fieldName, val) => {
                            setCcNewContractOverrides(prev => ({ ...prev, [fieldName]: val }));
                            setCcIdempotencyKey(null);
                          },
                        )}
                      </Col>
                    </Row>
                  </div>
                )}
                {ccDispatchResult && (
                  <Card
                    size="small"
                    style={{ marginTop: 12 }}
                    title="跨公司换签双文书发起结果"
                    extra={
                      ccDispatchResult.replayed ? (
                        <Tag color="blue">已提交（防重复）</Tag>
                      ) : (
                        <Tag color="green">已分体提交</Tag>
                      )
                    }
                  >
                    <Descriptions size="small" column={2}>
                      <Descriptions.Item label="换签组 ID">
                        {ccDispatchResult.cross_company_resign_group_id}
                      </Descriptions.Item>
                      <Descriptions.Item label="发送批次 ID">
                        #{ccDispatchResult.batch_id}
                      </Descriptions.Item>
                      <Descriptions.Item label="原公司 A 解除协议 ID">
                        #{ccDispatchResult.termination_contract_id}
                      </Descriptions.Item>
                      <Descriptions.Item label="新公司 B 新合同 ID">
                        #{ccDispatchResult.new_contract_id}
                      </Descriptions.Item>
                    </Descriptions>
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
                    title="本功能用于在人事台账中登记并归档社保专项确认书记录（绝不随入职自动签发，亦不自动向法大大发起线上电子签署）。"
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
                      person_id: undefined,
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
                      <Col xs={24} md={6}>
                        <Form.Item
                          label="选择员工"
                          name="person_id"
                          rules={[{ required: true, message: '请搜索并选择员工' }]}
                        >
                          <Select
                            aria-label="社保确认书选择员工"
                            showSearch
                            filterOption={false}
                            loading={personSearching}
                            placeholder="输入姓名或工号搜索员工"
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
                        <Col xs={24} md={16}>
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
                      登记留档确认书
                    </Button>
                  </Form>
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
