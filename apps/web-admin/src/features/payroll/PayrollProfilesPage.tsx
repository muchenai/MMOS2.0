import { useCallback, useEffect, useState } from 'react';
import { ScrollableListPage } from '@mmos/ui';
import {
  Alert,
  Button,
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
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import dayjs from 'dayjs';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import {
  payrollApi,
  type CostGradeCatalogItem,
  type PayrollEntityOptionRow,
  type PayrollProfileListRow,
  type PayrollProfilePersonOption,
} from './api';
import { PayrollProfileDetailDrawer } from './PayrollProfileDetailDrawer';
import { SALARY_LINE_LABELS, formatPamSummary, validatePersonIdNumber } from './presentation';

type ProfileTab = 'all' | 'PROJECT' | 'FUNCTIONAL' | 'conflict';
const PAGE_SIZE = 20;

function readInitialSearchFromUrl(): string {
  if (typeof window === 'undefined') return '';
  return (new URLSearchParams(window.location.search).get('search') || '').trim();
}

export function PayrollProfilesPage() {
  const screens = Grid.useBreakpoint();
  const [tab, setTab] = useState<ProfileTab>('all');
  const [searchInput, setSearchInput] = useState<string>(readInitialSearchFromUrl);
  const [appliedSearch, setAppliedSearch] = useState<string>(readInitialSearchFromUrl);
  const [entityId, setEntityId] = useState<number | undefined>(undefined);
  const [costLabel, setCostLabel] = useState<string>('');
  const [employmentStatus, setEmploymentStatus] = useState<string>('');
  const [page, setPage] = useState(1);
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const syncFromUrl = () => {
      const next = readInitialSearchFromUrl();
      setSearchInput(next);
      setAppliedSearch(next);
      setPage(1);
    };
    window.addEventListener('popstate', syncFromUrl);
    return () => window.removeEventListener('popstate', syncFromUrl);
  }, []);

  const [entities, setEntities] = useState<PayrollEntityOptionRow[]>([]);
  const [costCatalog, setCostCatalog] = useState<CostGradeCatalogItem[]>([]);
  const [selectedPersonId, setSelectedPersonId] = useState<number | null>(null);

  // Create profile modal
  const [createOpen, setCreateOpen] = useState(false);
  const [createForm] = Form.useForm();
  const createIsProbation = Form.useWatch('is_probation', createForm);
  const [personOptions, setPersonOptions] = useState<PayrollProfilePersonOption[]>([]);
  const [personLoading, setPersonLoading] = useState(false);
  const [createSubmitting, setCreateSubmitting] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Export plaintext modal
  const [exportOpen, setExportOpen] = useState(false);
  const [exportReason, setExportReason] = useState('');
  const [exportIncludePlain, setExportIncludePlain] = useState(true);
  const [exportSubmitting, setExportSubmitting] = useState(false);

  useEffect(() => {
    let active = true;
    payrollApi.entityOptions(true).then(res => {
      if (active) setEntities(res.items);
    }).catch(() => {});
    payrollApi.costGradeCatalog().then(res => {
      if (active) setCostCatalog(res.items);
    }).catch(() => {});
    return () => { active = false; };
  }, []);

  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        payrollApi.profiles(
          {
            search: appliedSearch,
            payroll_entity_id: entityId,
            salary_line: tab === 'PROJECT' || tab === 'FUNCTIONAL' ? tab : '',
            cost_label: costLabel,
            has_conflict: tab === 'conflict' ? true : undefined,
            employment_status: employmentStatus,
            offset: (page - 1) * PAGE_SIZE,
            limit: PAGE_SIZE,
          },
          signal,
        ),
      [appliedSearch, entityId, tab, costLabel, employmentStatus, page],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );

  async function loadPersonOptions(keyword = '') {
    setPersonLoading(true);
    try {
      const res = await payrollApi.personOptions(keyword, 20);
      setPersonOptions(res.items);
      setCreateError(prev => (prev?.startsWith('加载可选员工失败') ? null : prev));
    } catch (err) {
      setPersonOptions([]);
      const detail = err instanceof Error && err.message ? `：${err.message}` : '，请稍后重试';
      setCreateError(`加载可选员工失败${detail}`);
    } finally {
      setPersonLoading(false);
    }
  }

  function openCreateModal() {
    setCreateError(null);
    createForm.resetFields();
    createForm.setFieldsValue({
      effective_from: dayjs(),
      tax_type: 'WAGES_SALARIES',
      salary_line: 'PROJECT',
      p_amount: 0,
      p_unit: 'MONTHLY',
      a_amount: 0,
      a_unit: 'MONTHLY',
      m_amount: 0,
      m_unit: 'MONTHLY',
      is_probation: false,
      probation_ratio: 0.8,
      intern_probation_offset_days: 0,
    });
    setCreateOpen(true);
    loadPersonOptions('');
  }

  function handleSelectPerson(pid: number) {
    const opt = personOptions.find(p => p.person_id === pid);
    if (!opt) return;
    createForm.setFieldsValue({
      salary_line: opt.default_salary_line,
      // 人员选项只提供今天的建议值，建档应按所选生效日重新匹配。
      payroll_entity_id: undefined,
      p_unit: opt.default_p_unit,
      a_unit: opt.default_a_unit,
      m_unit: opt.default_m_unit,
      position_grade: opt.position_name,
    });
  }

  async function handleCreateProfile() {
    try {
      const v = await createForm.validateFields();
      setCreateSubmitting(true);
      setCreateError(null);
      const created = await payrollApi.createProfile({
        person_id: v.person_id,
        effective_from: v.effective_from.format('YYYY-MM-DD'),
        ...(v.payroll_entity_id != null ? { payroll_entity_id: v.payroll_entity_id } : {}),
        tax_type: v.tax_type,
        salary_line: v.salary_line,
        position_grade: (v.position_grade ?? '').trim(),
        default_performance_plan: (v.default_performance_plan ?? '').trim(),
        is_probation: Boolean(v.is_probation),
        probation_ratio: v.is_probation ? Number(v.probation_ratio ?? 0.8).toFixed(4) : '0.8000',
        probation_months: v.is_probation && v.probation_months != null ? Number(v.probation_months) : null,
        probation_end_date: v.is_probation && v.probation_end_date ? v.probation_end_date.format('YYYY-MM-DD') : null,
        intern_probation_offset_days: v.is_probation ? Number(v.intern_probation_offset_days ?? 0) : 0,
        p_amount: Number(v.p_amount ?? 0).toFixed(2),
        p_unit: v.p_unit,
        a_amount: Number(v.a_amount ?? 0).toFixed(2),
        a_unit: v.a_unit,
        m_amount: Number(v.m_amount ?? 0).toFixed(2),
        m_unit: v.m_unit,
        pm_guaranteed_performance: v.pm_guaranteed_performance != null ? Number(v.pm_guaranteed_performance).toFixed(2) : null,
        pm_guaranteed_until: v.pm_guaranteed_until ? v.pm_guaranteed_until.format('YYYY-MM-DD') : null,
        id_number: v.id_number ? v.id_number.trim() : null,
        approval_ref: (v.approval_ref ?? '').trim(),
        reason: (v.reason ?? '').trim(),
      });
      const gradeHint =
        created.cost_grade.in_delivery_scope === false
          ? '职能岗位不参与成本分级'
          : `自动定级 ${created.cost_grade.effective_label || '待补标签'}`;
      message.success(`已为 ${created.person_name} 建立薪资档案（${gradeHint}）`);
      if (created.cost_grade.specialist_m_nonzero) {
        message.warning('专员岗位管理补贴 M 非 0，已按 P+A+M 定级并纳入复核提示');
      }
      setCreateOpen(false);
      state.reload();
      setSelectedPersonId(created.person_id);
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      setCreateError(err instanceof Error ? err.message : '新建薪资档案失败');
    } finally {
      setCreateSubmitting(false);
    }
  }

  async function handleExportSensitive() {
    if (!exportReason.trim()) {
      message.error('导出薪资明细必须填写导出原因');
      return;
    }
    setExportSubmitting(true);
    try {
      const res = await payrollApi.exportSensitiveCsv({
        reason: exportReason.trim(),
        include_plaintext: exportIncludePlain,
      });
      const blob = new Blob([res.content_csv], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = res.filename;
      link.click();
      URL.revokeObjectURL(url);
      message.success(`已导出 ${res.row_count} 条薪资记录，本次导出已记入审计日志（记录编号 #${res.audit_log_id}）`);
      setExportOpen(false);
      setExportReason('');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '导出失败');
    } finally {
      setExportSubmitting(false);
    }
  }

  return (
    <>
      <ScrollableListPage
        title="个人薪资档案"
        activeKey={tab}
        onTabChange={key => {
          setTab(key as ProfileTab);
          setPage(1);
        }}
        tabs={[
          { key: 'all', label: '全部档案' },
          { key: 'PROJECT', label: '项目线' },
          { key: 'FUNCTIONAL', label: '职能线' },
          { key: 'conflict', label: '同日冲突待核' },
        ]}
        actions={
          <Space>
            <Button onClick={() => state.reload()}>刷新</Button>
            {state.data?.can_export_sensitive && (
              <Button onClick={() => setExportOpen(true)}>受控导出</Button>
            )}
            {state.data?.can_manage && (
              <Button type="primary" onClick={openCreateModal}>
                新建薪资档案
              </Button>
            )}
          </Space>
        }
        filters={
          <Space wrap>
            <Input.Search
              allowClear
              style={{ width: 220 }}
              placeholder="姓名 / 工号 / 职级"
              value={searchInput}
              onChange={event => setSearchInput(event.target.value)}
              onSearch={value => {
                setAppliedSearch(value.trim());
                setPage(1);
              }}
            />
            <Select
              allowClear
              style={{ width: 160 }}
              placeholder="公司发薪主体"
              value={entityId}
              onChange={val => {
                setEntityId(val);
                setPage(1);
              }}
              options={entities.map(e => ({ value: e.id, label: e.name }))}
            />
            <Select
              allowClear
              style={{ width: 150 }}
              placeholder="16项成本标签"
              value={costLabel || undefined}
              onChange={val => {
                setCostLabel(val ?? '');
                setPage(1);
              }}
              options={costCatalog.map(item => ({ value: item.label, label: item.label }))}
            />
            <Select
              allowClear
              style={{ width: 120 }}
              placeholder="在职状态"
              value={employmentStatus || undefined}
              onChange={val => {
                setEmploymentStatus(val ?? '');
                setPage(1);
              }}
              options={[
                { value: 'EMPLOYED', label: '在职' },
                { value: 'LEAVING', label: '离职中' },
                { value: 'PENDING_ONBOARDING', label: '待入职' },
                { value: 'LEFT', label: '已离职' },
              ]}
            />
          </Space>
        }
        summary={
          tab === 'conflict' ? (
            <Alert
              type="info"
              showIcon
              title="同一员工在同一生效日存在多条薪资变动时，需在此人工确认生效顺序。"
            />
          ) : undefined
        }
        footer={
          state.data ? (
            <Pagination
              current={page}
              pageSize={PAGE_SIZE}
              total={state.data.total}
              showSizeChanger={false}
              showTotal={total => `共 ${total} 份薪资档案`}
              onChange={setPage}
            />
          ) : null
        }
      >
        {!state.data ? (
          <ResourceState error={state.error} reload={state.reload} />
        ) : (
          <Table<PayrollProfileListRow>
            rowKey="person_id"
            bordered
            loading={state.loading}
            dataSource={state.data.items}
            pagination={false}
            scroll={{ x: 1840 }}
            locale={{ emptyText: '暂无个人薪资档案' }}
            columns={[
              { title: '工号', dataIndex: 'employee_no', width: 168, fixed: screens.lg ? 'left' : undefined, onCell: () => ({ style: { whiteSpace: 'nowrap' } }) },
              {
                title: '姓名',
                dataIndex: 'person_name',
                width: 120,
                fixed: screens.lg ? 'left' : undefined,
                render: (value: string, row) => (
                  <Space size={4} wrap>
                    <Typography.Link onClick={() => setSelectedPersonId(row.person_id)}>{value}</Typography.Link>
                    {row.has_conflict && <Tag color="red">冲突</Tag>}
                  </Space>
                ),
              },
              {
                title: '在职状态',
                dataIndex: 'employment_status',
                width: 96,
                render: (value: string) => <EnumTag domain="employment" value={value} />,
              },
              {
                title: '部门 / 岗位',
                key: 'org',
                width: 180,
                render: (_, row) => [row.department_name, row.position_name].filter(Boolean).join(' · ') || '—',
              },
              {
                title: '发薪主体',
                dataIndex: 'payroll_entity_name',
                width: 130,
                render: (value: string, row) => (
                  <Space size={4}>
                    <span>{value}</span>
                    {!row.payroll_entity_enabled && <Tag>已停用</Tag>}
                  </Space>
                ),
              },
              {
                title: '薪资线路',
                dataIndex: 'salary_line',
                width: 96,
                render: (value: string) => (
                  <Tag color={value === 'PROJECT' ? 'blue' : 'geekblue'}>
                    {SALARY_LINE_LABELS[value] ?? value}
                  </Tag>
                ),
              },
              {
                title: '当前 P / A / M 标准',
                key: 'pam',
                width: 240,
                ellipsis: true,
                onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                onCell: () => ({ style: { overflow: 'hidden' } }),
                render: (_, row) => {
                  const summary = formatPamSummary(row);
                  return (
                    <Typography.Text
                      ellipsis={{ tooltip: summary }}
                      style={{ display: 'block', maxWidth: '100%' }}
                    >
                      {summary}
                    </Typography.Text>
                  );
                },
              },
              {
                title: '生效成本标签',
                dataIndex: 'effective_cost_label',
                width: 185,
                render: (value: string, row) => {
                  if (value) {
                    return (
                      <Tag color={row.cost_source_mode === 'SPECIAL_PLAN' ? 'purple' : 'cyan'}>
                        {value}
                      </Tag>
                    );
                  }
                  if (row.cost_source_mode === 'TRANSFER_OUT_FUNCTIONAL' || row.cost_source_mode === 'CANCELLED_FUNCTIONAL') {
                    return <Tag>已取消（转出至职能）</Tag>;
                  }
                  if (row.cost_source_mode === 'FUNCTIONAL_EXEMPT' || row.salary_line === 'FUNCTIONAL') {
                    return <Tag>职能岗位不参与成本分级</Tag>;
                  }
                  return <Tag color="warning">待补标签</Tag>;
                },
              },
              {
                title: '唯一发薪卡（脱敏）',
                dataIndex: 'payroll_card_summary',
                width: 196,
                ellipsis: true,
                onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                render: (value: string | null) =>
                  value ? (
                    <Typography.Text ellipsis={{ tooltip: value }} style={{ display: 'block', maxWidth: '100%' }}>
                      {value}
                    </Typography.Text>
                  ) : (
                    <Typography.Text type="secondary">待绑定</Typography.Text>
                  ),
              },
              {
                title: '身份证号（脱敏）',
                dataIndex: 'id_number_masked',
                width: 204,
                onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                render: (value: string | null) => value ?? <Typography.Text type="secondary">未录入</Typography.Text>,
              },
              {
                title: '操作',
                key: 'actions',
                width: 104,
                fixed: 'right',
                onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                render: (_, row) => (
                  <Button type="link" size="small" style={{ paddingInline: 4 }} onClick={() => setSelectedPersonId(row.person_id)}>
                    档案详情
                  </Button>
                ),
              },
            ]}
          />
        )}
      </ScrollableListPage>

      <PayrollProfileDetailDrawer
        personId={selectedPersonId}
        entities={entities}
        onClose={() => setSelectedPersonId(null)}
        onChanged={state.reload}
      />

      <Modal
        open={createOpen}
        title="新建个人薪资档案"
        okText="建档并自动定级"
        cancelText="取消"
        width={760}
        confirmLoading={createSubmitting}
        onOk={handleCreateProfile}
        onCancel={() => setCreateOpen(false)}
        destroyOnHidden
      >
        {createError && <Alert type="error" showIcon style={{ marginBottom: 16 }} title={createError} />}
        <Form form={createForm} layout="vertical">
          <Form.Item
            name="person_id"
            label="选择员工（强制按人员 ID 建档，严禁按姓名模糊匹配）"
            rules={[{ required: true, message: '请选择目标员工' }]}
          >
            <Select
              showSearch
              filterOption={false}
              loading={personLoading}
              placeholder="输入姓名或工号检索未建档员工"
              onSearch={val => loadPersonOptions(val)}
              onChange={handleSelectPerson}
              options={personOptions.map(item => ({
                value: item.person_id,
                label: `${item.name}（${item.employee_no || `ID:${item.person_id}`} · ${item.department_name || '无部门'} / ${item.position_name || '无岗位'}）`,
              }))}
            />
          </Form.Item>
          <Row gutter={12}>
            <Col span={6}>
              <Form.Item name="effective_from" label="生效日期" rules={[{ required: true }]}>
                <DatePicker style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="payroll_entity_id" label="公司发薪主体">
                <Select allowClear placeholder="按生效日匹配" options={entities.map(e => ({ value: e.id, label: e.name }))} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="salary_line" label="薪资线路" rules={[{ required: true }]}>
                <Select
                  options={[
                    { value: 'PROJECT', label: '项目线' },
                    { value: 'FUNCTIONAL', label: '职能线' },
                  ]}
                />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="tax_type" label="报税类型" rules={[{ required: true }]}>
                <Select
                  options={[
                    { value: 'WAGES_SALARIES', label: '工资薪金' },
                    { value: 'CONTINUOUS_LABOR', label: '连续劳务' },
                    { value: 'NON_CONTINUOUS_LABOR', label: '非连续劳务' },
                    { value: 'LABOR_REMUNERATION', label: '劳务报酬（未细分）' },
                    { value: 'INTERN_STIPEND', label: '实习劳务' },
                  ]}
                />
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={12}>
            <Col span={8}>
              <Row gutter={8}>
                <Col span={14}>
                  <Form.Item name="p_amount" label="基础底薪 P" rules={[{ required: true }]}>
                    <InputNumber min={0} precision={2} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
                <Col span={10}>
                  <Form.Item name="p_unit" label="底薪单位" rules={[{ required: true }]}>
                    <Select options={[{ value: 'MONTHLY', label: '月薪' }, { value: 'DAILY', label: '日薪' }]} />
                  </Form.Item>
                </Col>
              </Row>
            </Col>
            <Col span={8}>
              <Row gutter={8}>
                <Col span={14}>
                  <Form.Item name="a_amount" label="能力补贴 A" rules={[{ required: true }]}>
                    <InputNumber min={0} precision={2} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
                <Col span={10}>
                  <Form.Item name="a_unit" label="能力单位" rules={[{ required: true }]}>
                    <Select options={[{ value: 'MONTHLY', label: '月薪' }, { value: 'DAILY', label: '日薪' }]} />
                  </Form.Item>
                </Col>
              </Row>
            </Col>
            <Col span={8}>
              <Row gutter={8}>
                <Col span={14}>
                  <Form.Item name="m_amount" label="管理补贴 M" rules={[{ required: true }]}>
                    <InputNumber min={0} precision={2} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
                <Col span={10}>
                  <Form.Item name="m_unit" label="管理单位" rules={[{ required: true }]}>
                    <Select options={[{ value: 'MONTHLY', label: '月薪' }, { value: 'DAILY', label: '日薪' }]} />
                  </Form.Item>
                </Col>
              </Row>
            </Col>
          </Row>
          <Row gutter={12}>
            <Col span={4}>
              <Form.Item name="is_probation" label="是否试用期" valuePropName="checked">
                <Switch />
              </Form.Item>
            </Col>
            {createIsProbation && (
              <>
                <Col span={5}>
                  <Form.Item
                    name="probation_ratio"
                    label="试用折算比例"
                    rules={[{ required: true, message: '请填写试用折算比例' }]}
                  >
                    <InputNumber min={0.1} max={1} step={0.05} precision={2} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
                <Col span={5}>
                  <Form.Item
                    name="probation_months"
                    label="试用期月数"
                    rules={[{ required: true, message: '请填写试用期月数' }]}
                  >
                    <InputNumber min={1} max={24} precision={0} style={{ width: '100%' }} placeholder="如 3" />
                  </Form.Item>
                </Col>
                <Col span={5}>
                  <Form.Item
                    name="probation_end_date"
                    label="预计转正日期"
                    rules={[{ required: true, message: '请选择预计转正日期' }]}
                  >
                    <DatePicker style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
                <Col span={5}>
                  <Form.Item name="intern_probation_offset_days" label="实习抵扣试用天数">
                    <InputNumber min={0} max={366} precision={0} style={{ width: '100%' }} placeholder="默认 0" />
                  </Form.Item>
                </Col>
              </>
            )}
          </Row>
          <Row gutter={12}>
            <Col span={6}>
              <Form.Item name="pm_guaranteed_performance" label="PM 保底绩效">
                <InputNumber min={0} precision={2} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="pm_guaranteed_until" label="保底截止日">
                <DatePicker style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="position_grade" label="岗位职级">
                <Input placeholder="自动带出岗位，可调整" maxLength={64} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="default_performance_plan" label="默认绩效方案">
                <Input placeholder="如 交付绩效A / PM绩效" maxLength={128} />
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="approval_ref" label="关联飞书审批单号">
                <Input placeholder="选填" maxLength={128} />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item
                name="id_number"
                label="身份证号（选填，加密保存）"
                rules={[
                  {
                    validator: (_, value?: string) => {
                      if (!value || !value.trim()) return Promise.resolve();
                      const err = validatePersonIdNumber(value);
                      return err ? Promise.reject(new Error(err)) : Promise.resolve();
                    },
                  },
                ]}
              >
                <Input.Password autoComplete="off" maxLength={32} placeholder="加密保存，列表默认隐藏出生日期" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="reason" label="建档备注">
            <Input placeholder="建档自动按招行优先初始化唯一发薪卡并自动计算 16 项成本标签" maxLength={500} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        open={exportOpen}
        title="受控导出个人薪资档案 CSV"
        okText="确认导出并记入审计"
        cancelText="取消"
        confirmLoading={exportSubmitting}
        onOk={handleExportSensitive}
        onCancel={() => setExportOpen(false)}
        destroyOnHidden
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          title="本次导出将记录操作人、导出原因与审计日志，请注意敏感信息保密。"
        />
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Space>
            <span>包含发薪卡号与身份证号明文：</span>
            <Switch checked={exportIncludePlain} onChange={setExportIncludePlain} />
          </Space>
          <Input.TextArea
            rows={2}
            placeholder="必填：导出原因（如 2026 年 12 月发薪前银行代发盘核验）"
            value={exportReason}
            onChange={e => setExportReason(e.target.value)}
            maxLength={500}
          />
        </Space>
      </Modal>
    </>
  );
}

export default PayrollProfilesPage;
