import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  DatePicker,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Pagination,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs, { type Dayjs } from 'dayjs';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import type { BatchDispatchSeedPerson } from './ContractBatchDispatchModal';
import { contractDispatchApi, type ResolvedBatchPerson } from './contractDispatchApi';
import {
  contractScenariosApi,
  type InternRetentionDraft,
  type PersonScenarioContractItem,
} from './contractScenariosApi';

const STATUS_META: Record<string, { label: string; color: string }> = {
  DRAFT: { label: '待人事核定', color: 'gold' },
  READY: { label: '已核定待发单', color: 'blue' },
  DISPATCHED: { label: '已转批量发单', color: 'green' },
  CANCELLED: { label: '已取消', color: 'default' },
};

const SOURCE_LABELS: Record<string, string> = {
  PAYROLL_FUSION: '双线考勤融合',
  RETENTION_LEDGER: '稳岗累计出勤台账',
  MANUAL_IMPORT: '人工核定导入',
};

function formatDeductedMonths(value: string | null | undefined): string {
  if (!value) return '—';
  const num = Number(value);
  if (!Number.isFinite(num)) return value;
  return num.toFixed(2).replace(/\.?0+$/, '');
}

function defaultEditStatus(row: InternRetentionDraft | null): EditDraftValues['status'] {
  if (!row) return undefined;
  return row.status === 'READY' || row.status === 'CANCELLED' ? row.status : 'READY';
}

export interface ContractInternRetentionTabProps {
  canDispatch: boolean;
  onDispatchDraft: (seed: BatchDispatchSeedPerson) => void;
}

interface EditDraftValues {
  target_company_id?: number;
  verified_effective_days?: number | null;
  confirmed_probation_months?: string;
  confirmed_regular_salary?: number | null;
  confirmed_probation_salary?: number | null;
  agreed_start_date?: Dayjs | string | null;
  status?: 'DRAFT' | 'READY' | 'CANCELLED';
}

interface CreateDraftValues {
  person_id: number;
  approval_instance_key: string;
  source_intern_contract_id?: number;
  target_company_id?: number;
  attendance_source: 'PAYROLL_FUSION' | 'RETENTION_LEDGER' | 'MANUAL_IMPORT';
  verified_effective_days?: number | null;
  overtime_hours_excluded?: number | null;
  agreed_start_date?: Dayjs | string | null;
}

function formatDateField(value: Dayjs | string | null | undefined): string | null {
  if (!value) return null;
  return dayjs.isDayjs(value) ? value.format('YYYY-MM-DD') : value;
}

export function ContractInternRetentionTab({
  canDispatch,
  onDispatchDraft,
}: ContractInternRetentionTabProps) {
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined);
  const [search, setSearch] = useState('');
  const [submittedSearch, setSubmittedSearch] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const [editing, setEditing] = useState<InternRetentionDraft | null>(null);
  const [form] = Form.useForm<EditDraftValues>();
  const editStatus = Form.useWatch('status', form);
  const requireConfirmedForReady = (editStatus ?? defaultEditStatus(editing)) === 'READY';
  const saveMut = useMutation();

  // 新建留任核定弹窗状态
  const [createOpen, setCreateOpen] = useState(false);
  const [createForm] = Form.useForm<CreateDraftValues>();
  const createMut = useMutation();
  const [personOptions, setPersonOptions] = useState<ResolvedBatchPerson[]>([]);
  const [personSearching, setPersonSearching] = useState(false);
  const [personContracts, setPersonContracts] = useState<PersonScenarioContractItem[]>([]);
  const [contractsLoading, setContractsLoading] = useState(false);
  const searchSeqRef = useRef(0);
  const searchAbortRef = useRef<AbortController | null>(null);
  const contractSeqRef = useRef(0);
  const contractAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      searchSeqRef.current += 1;
      searchAbortRef.current?.abort();
      contractSeqRef.current += 1;
      contractAbortRef.current?.abort();
    };
  }, []);

  async function searchPeople(q: string) {
    searchAbortRef.current?.abort();
    const controller = new AbortController();
    searchAbortRef.current = controller;
    const seq = ++searchSeqRef.current;
    setPersonSearching(true);
    try {
      const res = await contractDispatchApi.resolvePeople(
        { query: q.trim(), page: 1, limit: 30 },
        controller.signal,
      );
      if (searchSeqRef.current !== seq || controller.signal.aborted) return;
      setPersonOptions(res.matched ?? []);
    } catch (err) {
      if (
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError') ||
        searchSeqRef.current !== seq
      ) {
        return;
      }
      message.error(err instanceof Error ? err.message : '搜索员工失败，请重试');
    } finally {
      if (searchSeqRef.current === seq) setPersonSearching(false);
    }
  }

  async function loadContractsForPerson(personId: number | undefined) {
    contractAbortRef.current?.abort();
    const seq = ++contractSeqRef.current;
    setPersonContracts([]);
    if (!personId) {
      setContractsLoading(false);
      return;
    }
    const controller = new AbortController();
    contractAbortRef.current = controller;
    setContractsLoading(true);
    try {
      const res = await contractScenariosApi.listPersonContracts(personId, controller.signal);
      if (contractSeqRef.current !== seq || controller.signal.aborted) return;
      setPersonContracts(res.items ?? []);
    } catch {
      if (contractSeqRef.current === seq) setPersonContracts([]);
    } finally {
      if (contractSeqRef.current === seq) setContractsLoading(false);
    }
  }

  function openCreateModal() {
    createForm.resetFields();
    createForm.setFieldsValue({
      attendance_source: 'MANUAL_IMPORT',
      overtime_hours_excluded: 0,
    });
    createMut.reset();
    setPersonContracts([]);
    setCreateOpen(true);
    void searchPeople('');
  }

  function closeCreateModal(force = false) {
    if (!force && createMut.pending) return;
    searchSeqRef.current += 1;
    searchAbortRef.current?.abort();
    searchAbortRef.current = null;
    contractSeqRef.current += 1;
    contractAbortRef.current?.abort();
    contractAbortRef.current = null;
    setPersonSearching(false);
    setContractsLoading(false);
    createForm.resetFields();
    createMut.reset();
    setPersonContracts([]);
    setCreateOpen(false);
  }

  async function handleCreateSubmit() {
    const values = await createForm.validateFields();
    await createMut.run(
      () =>
        contractScenariosApi.createInternRetention({
          person_id: Number(values.person_id),
          approval_instance_key: values.approval_instance_key.trim(),
          source_intern_contract_id: values.source_intern_contract_id ?? null,
          target_company_id: values.target_company_id ?? null,
          attendance_source: values.attendance_source,
          attendance_period_key: '',
          verified_effective_days:
            values.verified_effective_days !== undefined && values.verified_effective_days !== null
              ? values.verified_effective_days
              : null,
          overtime_hours_excluded: values.overtime_hours_excluded ?? 0,
          agreed_start_date: formatDateField(values.agreed_start_date),
          period_entries: [],
          field_overrides: {},
        }),
      created => {
        message.success(
          created.created
            ? `已新建「${created.person_name}」的实习留任核定记录`
            : `已匹配到同审批单号的留任核定记录（${created.person_name}）`,
        );
        closeCreateModal(true);
        listState.reload();
      },
    );
  }

  const loadList = useCallback(
    (signal: AbortSignal) =>
      contractScenariosApi.listInternRetentions(
        {
          status: statusFilter,
          search: submittedSearch,
          offset: (page - 1) * pageSize,
          limit: pageSize,
        },
        signal,
      ),
    [statusFilter, submittedSearch, page],
  );
  const listState = useResource(loadList, { refreshOnPermissionsChanged: true });

  const loadOptions = useCallback(
    (signal: AbortSignal) => contractScenariosApi.options(signal),
    [],
  );
  const optionsState = useResource(loadOptions, { refreshOnPermissionsChanged: true });

  function closeDrawer() {
    if (saveMut.pending) return;
    form.resetFields();
    saveMut.reset();
    setEditing(null);
  }

  function openEdit(row: InternRetentionDraft) {
    form.resetFields();
    saveMut.reset();
    setEditing(row);
    form.setFieldsValue({
      target_company_id: row.target_company_id ?? undefined,
      verified_effective_days:
        row.verified_effective_days !== null && row.verified_effective_days !== undefined
          ? Number(row.verified_effective_days)
          : undefined,
      confirmed_probation_months:
        row.confirmed_probation_months || row.suggested_probation_display || '',
      confirmed_regular_salary:
        row.confirmed_regular_salary !== null && row.confirmed_regular_salary !== undefined
          ? Number(row.confirmed_regular_salary)
          : undefined,
      confirmed_probation_salary:
        row.confirmed_probation_salary !== null && row.confirmed_probation_salary !== undefined
          ? Number(row.confirmed_probation_salary)
          : undefined,
      agreed_start_date: row.agreed_start_date ? dayjs(row.agreed_start_date) : null,
      status: defaultEditStatus(row) ?? 'READY',
    });
  }

  async function handleSave(values: EditDraftValues) {
    if (!editing) return;
    await saveMut.run(
      () =>
        contractScenariosApi.updateInternRetention(editing.id, {
          target_company_id: values.target_company_id ?? null,
          verified_effective_days:
            values.verified_effective_days !== undefined && values.verified_effective_days !== null
              ? values.verified_effective_days
              : null,
          confirmed_probation_months: values.confirmed_probation_months ?? '',
          confirmed_regular_salary:
            values.confirmed_regular_salary !== undefined && values.confirmed_regular_salary !== null
              ? values.confirmed_regular_salary
              : null,
          confirmed_probation_salary:
            values.confirmed_probation_salary !== undefined &&
            values.confirmed_probation_salary !== null
              ? values.confirmed_probation_salary
              : null,
          agreed_start_date: formatDateField(values.agreed_start_date),
          status: values.status ?? 'DRAFT',
        }),
      () => {
        message.success('实习留任信息核定已保存');
        form.resetFields();
        saveMut.reset();
        setEditing(null);
        listState.reload();
      },
    );
  }

  const columns: ColumnsType<InternRetentionDraft> = [
    { title: '姓名', dataIndex: 'person_name', width: 100 },
    { title: '员工编号', dataIndex: 'employee_no', width: 120, render: v => v || '—' },
    { title: '留任审批单号', dataIndex: 'approval_instance_key', width: 150, ellipsis: true },
    { title: '拟签甲方公司', dataIndex: 'target_company_name', width: 180, render: v => v || '—' },
    {
      title: '有效出勤天数（不含加班）',
      width: 220,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: (_, row) =>
        row.verified_effective_days !== null && row.verified_effective_days !== undefined ? (
          <div>
            <Typography.Text strong>{row.verified_effective_days} 天</Typography.Text>
            <div style={{ fontSize: 12, color: '#8c8c8c' }}>
              来源：{SOURCE_LABELS[row.attendance_source] ?? '其他来源'}
              {Number(row.overtime_hours_excluded || 0) > 0
                ? `（已剔除加班 ${row.overtime_hours_excluded}h）`
                : ''}
            </div>
          </div>
        ) : (
          <Tag color="warning">出勤缺失待补录</Tag>
        ),
    },
    {
      title: '抵扣月数',
      dataIndex: 'deducted_months',
      width: 100,
      render: (v: string | null | undefined) => (v ? `${formatDeductedMonths(v)} 月` : '—'),
    },
    {
      title: '建议试用期',
      dataIndex: 'suggested_probation_display',
      width: 110,
      render: v =>
        v === '/' ? (
          <Tag color="green">/（满 65.25 天免试用）</Tag>
        ) : v ? (
          `${v} 个月`
        ) : (
          <Typography.Text type="secondary">待补出勤</Typography.Text>
        ),
    },
    {
      title: '人事核定试用期',
      dataIndex: 'confirmed_probation_months',
      width: 120,
      render: v => v || '—',
    },
    {
      title: '核定转正薪资',
      dataIndex: 'confirmed_regular_salary',
      width: 120,
      render: v => (v ? `¥${v}` : '—'),
    },
    { title: '约定开始日', dataIndex: 'agreed_start_date', width: 120, render: v => v || '—' },
    {
      title: '状态',
      dataIndex: 'status',
      width: 120,
      render: (st: string) => {
        const meta = STATUS_META[st] ?? { label: '状态待识别', color: 'default' };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    {
      title: '操作',
      fixed: 'right',
      width: 190,
      render: (_, row) => (
        <div style={{ display: 'inline-flex', gap: 6, whiteSpace: 'nowrap' }}>
          {canDispatch && row.status !== 'DISPATCHED' && (
            <Button type="link" size="small" style={{ padding: 0 }} onClick={() => openEdit(row)}>
              核定编辑
            </Button>
          )}
          {canDispatch && row.status === 'READY' && (
            <Button
              type="link"
              size="small"
              style={{ padding: 0 }}
              onClick={() =>
                onDispatchDraft({
                  itemKey: `retention-${row.id}`,
                  personId: row.person_id,
                  internRetentionDraftId: row.id,
                  replacesContractId: row.source_intern_contract_id ?? null,
                  companyId: row.target_company_id ?? null,
                  name: row.person_name || `#${row.person_id}`,
                  employeeNo: row.employee_no || '',
                  scene: 'CONVERSION',
                })
              }
            >
              转入批量发单
            </Button>
          )}
        </div>
      ),
    },
  ];

  const companies = (optionsState.data?.companies ?? []) as Array<{ id: number; name: string }>;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', minWidth: 0 }}>
      <Alert
        type="info"
        showIcon
        title="实习留任试用期抵扣口径（不含加班）"
        description="支持手动新建留任核定记录，系统按有效出勤天数 ÷ 21.75 折算可抵扣试用期月数（满 65.25 天建议免试用期），并按考勤与合同规则预检。缺少出勤数据时不会按 0 天默认计算，请人事核定薪资、试用期与开始日期后再发起正式合同签署。"
      />

      <Card size="small">
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: 8,
            alignItems: 'center',
            justifyContent: 'space-between',
            marginBottom: 12,
          }}
        >
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <Input.Search
              aria-label="搜索留任员工或审批单号"
              placeholder="姓名 / 员工编号 / 留任审批单号"
              style={{ width: 300, maxWidth: '100%' }}
              value={search}
              onChange={e => setSearch(e.target.value)}
              onSearch={val => {
                setPage(1);
                setSubmittedSearch(val.trim());
              }}
              allowClear
            />
            <Select
              aria-label="筛选留任信息状态"
              placeholder="核定状态"
              allowClear
              style={{ width: 150 }}
              value={statusFilter}
              onChange={v => {
                setPage(1);
                setStatusFilter(v);
              }}
              options={Object.entries(STATUS_META).map(([value, meta]) => ({
                value,
                label: meta.label,
              }))}
            />
          </div>
          <Space wrap>
            {canDispatch && (
              <Button type="primary" onClick={openCreateModal}>
                新建留任核定
              </Button>
            )}
            <Button onClick={() => listState.reload()}>刷新</Button>
          </Space>
        </div>

        {listState.error ? (
          <ResourceState error={listState.error} reload={listState.reload} />
        ) : (
          <>
            <Table<InternRetentionDraft>
              rowKey="id"
              size="small"
              bordered
              loading={listState.loading}
              dataSource={listState.data?.items ?? []}
              columns={columns}
              scroll={{ x: 'max-content' }}
              pagination={false}
              locale={{
                emptyText: (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无实习留任核定记录" />
                ),
              }}
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
              <Pagination
                current={page}
                pageSize={pageSize}
                total={listState.data?.total ?? 0}
                showSizeChanger={false}
                onChange={setPage}
              />
            </div>
          </>
        )}
      </Card>

      <Drawer
        open={Boolean(editing)}
        title={editing ? `核定实习留任信息：${editing.person_name}` : '核定实习留任信息'}
        size={520}
        onClose={closeDrawer}
        destroyOnHidden
        extra={
          <Button type="primary" loading={saveMut.pending} onClick={() => form.submit()}>
            保存核定
          </Button>
        }
      >
        {saveMut.error && (
          <Alert
            type="error"
            showIcon
            title={saveMut.error.message}
            style={{ marginBottom: 12 }}
          />
        )}
        {editing && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 12 }}
            title={`系统测算建议试用期：${editing.suggested_probation_display || '出勤缺失待补'}`}
            description={`当前有效出勤（不含加班）：${editing.verified_effective_days ?? '未核定'} 天，已剔除加班 ${editing.overtime_hours_excluded} 小时，折算抵扣 ${formatDeductedMonths(editing.deducted_months)} 月。绝不沿用实习日薪或薪资证明金额。`}
          />
        )}
        <Form form={form} layout="vertical" disabled={saveMut.pending} onFinish={handleSave}>
          <Form.Item
            label="目标签约主体公司"
            name="target_company_id"
            rules={
              requireConfirmedForReady
                ? [{ required: true, message: '请选择目标签约主体公司' }]
                : undefined
            }
          >
            <Select
              allowClear
              placeholder="选择签约主体公司"
              options={companies.map(c => ({ value: c.id, label: c.name }))}
            />
          </Form.Item>
          <Form.Item label="核定有效出勤天数（不含加班）" name="verified_effective_days">
            <InputNumber min={0} step={0.25} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item
            label="人事核定试用期（满 65.25 天填 /）"
            name="confirmed_probation_months"
            rules={
              requireConfirmedForReady
                ? [{ required: true, whitespace: true, message: '请填写人事核定试用期（免试用填 /）' }]
                : undefined
            }
          >
            <Input placeholder="例如：/ 或 1 或 1.50" />
          </Form.Item>
          <Form.Item
            label="人事核定转正基本工资（元/月）"
            name="confirmed_regular_salary"
            rules={
              requireConfirmedForReady
                ? [{ required: true, message: '请填写核定转正基本工资' }]
                : undefined
            }
          >
            <InputNumber min={1} precision={2} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="人事核定试用期基本工资（元/月，免试用可留空）" name="confirmed_probation_salary">
            <InputNumber min={1} precision={2} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item
            label="留任合同约定开始日期"
            name="agreed_start_date"
            rules={
              requireConfirmedForReady
                ? [{ required: true, message: '请填写留任合同约定开始日期' }]
                : undefined
            }
          >
            <DatePicker style={{ width: '100%' }} format="YYYY-MM-DD" placeholder="选择开始日期" />
          </Form.Item>
          <Form.Item label="核定状态" name="status">
            <Select
              options={[
                { value: 'DRAFT', label: '待人事核定' },
                { value: 'READY', label: '已核定待发单' },
                { value: 'CANCELLED', label: '取消办理' },
              ]}
            />
          </Form.Item>
        </Form>
      </Drawer>

      <Modal
        open={createOpen}
        title="新建实习留任核定"
        width={600}
        onCancel={() => closeCreateModal()}
        onOk={() => void handleCreateSubmit()}
        okText="创建核定记录"
        confirmLoading={createMut.pending}
        destroyOnHidden
      >
        {createMut.error && (
          <Alert
            type="error"
            showIcon
            style={{ marginBottom: 12 }}
            title={createMut.error.message}
          />
        )}
        <Form form={createForm} layout="vertical" disabled={createMut.pending}>
          <Form.Item
            label="选择实习生"
            name="person_id"
            rules={[{ required: true, message: '请搜索并选择实习生' }]}
          >
            <Select
              aria-label="选择留任实习生"
              showSearch
              filterOption={false}
              loading={personSearching}
              placeholder="输入姓名或工号搜索实习生"
              onSearch={q => void searchPeople(q)}
              onChange={val => {
                createForm.setFieldValue('source_intern_contract_id', undefined);
                const picked = personOptions.find(p => p.person_id === val);
                createForm.setFieldValue('target_company_id', picked?.company_id ?? undefined);
                void loadContractsForPerson(val);
              }}
              options={personOptions.map(p => ({
                value: p.person_id,
                label: `${p.name}（${p.employee_no || '无工号'}${p.department_name ? ` · ${p.department_name}` : ''}）`,
              }))}
            />
          </Form.Item>
          <Form.Item
            label="关联留任审批单号"
            name="approval_instance_key"
            rules={[{ required: true, whitespace: true, message: '请输入留任审批单号' }]}
          >
            <Input maxLength={128} placeholder="例如：FEISHU-RETENTION-202612-001" />
          </Form.Item>
          <Form.Item label="原实习协议（可选，用于新签无缝衔接）" name="source_intern_contract_id">
            <Select
              aria-label="选择原实习协议"
              allowClear
              loading={contractsLoading}
              placeholder="先选择实习生后可下拉选择原实习协议"
              options={personContracts.map(c => ({
                value: c.id,
                label: c.label,
              }))}
            />
          </Form.Item>
          <Form.Item label="目标签约主体公司（可选）" name="target_company_id">
            <Select
              aria-label="选择目标签约主体公司"
              allowClear
              placeholder="选择拟签正式劳动合同的甲方公司"
              options={companies.map(c => ({ value: c.id, label: c.name }))}
            />
          </Form.Item>
          <Form.Item
            label="实习期出勤数据来源"
            name="attendance_source"
            rules={[{ required: true, message: '请选择出勤数据来源' }]}
          >
            <Select
              aria-label="选择出勤数据来源"
              options={[
                { value: 'MANUAL_IMPORT', label: '人工核定导入' },
                { value: 'PAYROLL_FUSION', label: '双线考勤融合' },
                { value: 'RETENTION_LEDGER', label: '稳岗累计出勤台账' },
              ]}
            />
          </Form.Item>
          <Form.Item
            label="有效出勤天数（不含加班，留空则按所选来源自动读取或待补录）"
            name="verified_effective_days"
          >
            <InputNumber min={0} step={0.25} style={{ width: '100%' }} placeholder="例如：65.25" />
          </Form.Item>
          <Form.Item label="拟定留任合同开始日期（可选）" name="agreed_start_date">
            <DatePicker style={{ width: '100%' }} format="YYYY-MM-DD" placeholder="选择开始日期" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
