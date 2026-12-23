import { useCallback, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Drawer,
  Form,
  Input,
  InputNumber,
  Pagination,
  Select,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import type { BatchDispatchSeedPerson } from './ContractBatchDispatchModal';
import {
  contractScenariosApi,
  type InternRetentionDraft,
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
  agreed_start_date?: string;
  status?: 'DRAFT' | 'READY' | 'CANCELLED';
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
      agreed_start_date: row.agreed_start_date ?? '',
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
          agreed_start_date: values.agreed_start_date ? values.agreed_start_date : null,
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
      width: 170,
      render: (_, row) =>
        row.verified_effective_days !== null && row.verified_effective_days !== undefined ? (
          <div>
            <Typography.Text strong>{row.verified_effective_days} 天</Typography.Text>
            <div style={{ fontSize: 12, color: '#8c8c8c' }}>
              来源：{SOURCE_LABELS[row.attendance_source] ?? row.attendance_source}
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
        const meta = STATUS_META[st] ?? { label: st, color: 'default' };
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
        description="实习生在飞书通过留任审批后将自动同步至此列表；系统按有效出勤天数 ÷ 21.75 折算可抵扣试用期月数（满 65.25 天建议免试用期）。缺少出勤数据时不会按 0 天默认计算，请人事核定薪资、试用期与开始日期后再发起正式合同签署。"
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
              style={{ width: 260 }}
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
          <Button onClick={() => listState.reload()}>刷新</Button>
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
            <Input type="date" />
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
    </div>
  );
}
