import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import {
  contractTemplatesApi,
  type ContractDispatchRuleItem,
  type ContractDispatchRuleSimulateOut,
} from './contractTemplatesApi';

const SCENE_OPTIONS = [
  { value: 'ONBOARDING', label: '入职' },
  { value: 'RENEWAL', label: '续签' },
  { value: 'CONVERSION', label: '实习留任' },
];

const SCENE_LABELS: Record<string, string> = {
  ONBOARDING: '入职',
  RENEWAL: '续签',
  CONVERSION: '实习留任',
};

const TRIGGER_LABELS: Record<string, { label: string; color: string }> = {
  MANUAL_CONFIRM: { label: '人工预览确认发送', color: 'blue' },
  AUTO_DISPATCH: { label: '自动发送（入职/续签）', color: 'purple' },
};

const PAY_UNIT_OPTIONS = [
  { value: '', label: '不限' },
  { value: 'MONTHLY', label: '月薪' },
  { value: 'DAILY', label: '日薪' },
  { value: 'HOURLY', label: '时薪' },
];

const AUTO_DISPATCH_EMPLOYMENT_TYPES = new Set(['FULL_TIME', 'STUDENT_INTERN', 'FORMER_INTERN']);

export function ContractDispatchRulesTab({ canManage }: { canManage: boolean }) {
  const [sceneFilter, setSceneFilter] = useState<string | undefined>();
  const [enabledFilter, setEnabledFilter] = useState<boolean | undefined>();
  const [templateFilter, setTemplateFilter] = useState<number | undefined>();

  const loadRules = useCallback(
    (signal: AbortSignal) =>
      contractTemplatesApi.listRules(
        {
          ...(sceneFilter ? { scene: sceneFilter } : {}),
          ...(enabledFilter !== undefined ? { is_enabled: enabledFilter } : {}),
          ...(templateFilter ? { template_id: templateFilter } : {}),
        },
        signal,
      ),
    [sceneFilter, enabledFilter, templateFilter],
  );
  const state = useResource(loadRules, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  const [editOpen, setEditOpen] = useState(false);
  const [editingRule, setEditingRule] = useState<ContractDispatchRuleItem | null>(null);
  const [form] = Form.useForm();
  const saveMut = useMutation();
  const toggleMut = useMutation();

  const watchedScene = Form.useWatch('scene', form) as string | undefined;
  const watchedEmploymentTypes = Form.useWatch('employment_types', form) as string[] | undefined;
  const watchedTriggerMode = Form.useWatch('trigger_mode', form) as string | undefined;

  const canAutoDispatch =
    (watchedScene === 'ONBOARDING' || watchedScene === 'RENEWAL') &&
    Array.isArray(watchedEmploymentTypes) &&
    watchedEmploymentTypes.length > 0 &&
    watchedEmploymentTypes.every(t => AUTO_DISPATCH_EMPLOYMENT_TYPES.has(t));

  useEffect(() => {
    if (editOpen && !canAutoDispatch && watchedTriggerMode === 'AUTO_DISPATCH') {
      form.setFieldValue('trigger_mode', 'MANUAL_CONFIRM');
    }
  }, [editOpen, canAutoDispatch, watchedTriggerMode, form]);

  const [simOpen, setSimOpen] = useState(false);
  const [simForm] = Form.useForm();
  const [simResult, setSimResult] = useState<ContractDispatchRuleSimulateOut | null>(null);
  const simMut = useMutation();

  const data = state.data;

  function openCreateModal() {
    setEditingRule(null);
    form.resetFields();
    form.setFieldsValue({
      scene: 'ONBOARDING',
      trigger_mode: 'MANUAL_CONFIRM',
      priority: 100,
      is_enabled: false,
      pay_unit: '',
      company_ids: [],
      employment_types: [],
      department_ids: [],
      position_ids: [],
      position_keywords_text: '',
    });
    saveMut.reset();
    setEditOpen(true);
  }

  function openEditModal(row: ContractDispatchRuleItem) {
    setEditingRule(row);
    form.resetFields();
    form.setFieldsValue({
      name: row.name,
      scene: row.scene,
      trigger_mode: row.trigger_mode,
      priority: row.priority,
      is_enabled: row.is_enabled,
      template_id: row.template_id,
      company_ids: row.company_ids,
      employment_types: row.employment_types,
      department_ids: row.department_ids,
      position_ids: row.position_ids,
      position_keywords_text: row.position_keywords.join(', '),
      pay_unit: row.pay_unit || '',
      salary_min: row.salary_min ? Number(row.salary_min) : undefined,
      salary_max: row.salary_max ? Number(row.salary_max) : undefined,
    });
    saveMut.reset();
    setEditOpen(true);
  }

  async function handleSaveRule() {
    const values = await form.validateFields();
    const keywords = String(values.position_keywords_text || '')
      .split(/[,，\n]/)
      .map(s => s.trim())
      .filter(Boolean);
    const common = {
      name: values.name.trim(),
      scene: values.scene,
      trigger_mode: values.trigger_mode,
      priority: Number(values.priority ?? 100),
      is_enabled: Boolean(values.is_enabled),
      template_id: Number(values.template_id),
      company_ids: (values.company_ids ?? []).map(Number),
      employment_types: values.employment_types ?? [],
      department_ids: (values.department_ids ?? []).map(Number),
      position_ids: (values.position_ids ?? []).map(Number),
      position_keywords: keywords,
      pay_unit: values.pay_unit || '',
      salary_min:
        values.salary_min !== undefined && values.salary_min !== null
          ? String(values.salary_min)
          : null,
      salary_max:
        values.salary_max !== undefined && values.salary_max !== null
          ? String(values.salary_max)
          : null,
    };
    if (editingRule) {
      await saveMut.run(
        () =>
          contractTemplatesApi.updateRule(editingRule.id, {
            ...common,
            clear_salary_min: common.salary_min === null,
            clear_salary_max: common.salary_max === null,
          }),
        () => {
          message.success('发送规则已更新');
          setEditOpen(false);
          state.reload();
        },
      );
    } else {
      await saveMut.run(
        () => contractTemplatesApi.createRule(common),
        () => {
          message.success('发送规则已创建');
          setEditOpen(false);
          state.reload();
        },
      );
    }
  }

  async function handleToggle(row: ContractDispatchRuleItem) {
    await toggleMut.run(
      () => contractTemplatesApi.toggleRule(row.id, { is_enabled: !row.is_enabled }),
      () => {
        message.success(!row.is_enabled ? '规则已启用' : '规则已停用');
        state.reload();
      },
    );
  }

  async function handleSimulate() {
    const values = await simForm.validateFields();
    await simMut.run(
      () =>
        contractTemplatesApi.simulateRule({
          scene: values.scene,
          company_id: values.company_id ?? null,
          employment_type: values.employment_type || '',
          department_id: values.department_id ?? null,
          position_id: values.position_id ?? null,
          position_name: (values.position_name || '').trim(),
          pay_unit: values.pay_unit || '',
          salary_amount:
            values.salary_amount !== undefined && values.salary_amount !== null
              ? String(values.salary_amount)
              : null,
        }),
      res => {
        setSimResult(res);
      },
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', minWidth: 0 }}>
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
          <Select
            aria-label="筛选规则场景"
            placeholder="适用场景"
            allowClear
            style={{ width: 130 }}
            value={sceneFilter}
            onChange={setSceneFilter}
            options={SCENE_OPTIONS}
          />
          <Select
            aria-label="筛选规则状态"
            placeholder="启停状态"
            allowClear
            style={{ width: 120 }}
            value={enabledFilter}
            onChange={setEnabledFilter}
            options={[
              { value: true, label: '已启用' },
              { value: false, label: '已停用' },
            ]}
          />
          <Select
            aria-label="筛选关联模板"
            placeholder="关联模板"
            allowClear
            style={{ width: 200 }}
            value={templateFilter}
            onChange={setTemplateFilter}
            options={(data?.template_options ?? []).map(t => ({
              value: t.id,
              label: `${t.name}（${t.code}）`,
            }))}
          />
          <Button onClick={state.reload}>刷新</Button>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          <Button
            onClick={() => {
              simForm.resetFields();
              simForm.setFieldsValue({ scene: sceneFilter || 'ONBOARDING', pay_unit: '' });
              setSimResult(null);
              simMut.reset();
              setSimOpen(true);
            }}
          >
            模拟匹配测试
          </Button>
          {canManage && (
            <Button type="primary" onClick={openCreateModal}>
              新建发送规则
            </Button>
          )}
        </div>
      </div>

      {data && data.shadow_warnings.length > 0 && (
        <Alert
          type="warning"
          showIcon
          title={`检测到 ${data.shadow_warnings.length} 条宽规则遮蔽提醒`}
          description={data.shadow_warnings.map(w => w.message).join('；')}
        />
      )}

      {toggleMut.error && (
        <Alert
          type="error"
          showIcon
          title={toggleMut.error.message}
          closable
          onClose={toggleMut.reset}
        />
      )}

      {state.error ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<ContractDispatchRuleItem>
          rowKey="id"
          loading={state.loading}
          dataSource={data?.items ?? []}
          scroll={{ x: 'max-content' }}
          pagination={false}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无合同发送规则" />
            ),
          }}
          columns={[
            {
              title: '优先级',
              dataIndex: 'priority',
              width: 85,
              render: (v: number) => <Tag color="geekblue">{v}</Tag>,
            },
            { title: '规则名称', dataIndex: 'name', width: 200 },
            {
              title: '适用场景',
              width: 100,
              render: (_, row) => SCENE_LABELS[row.scene] ?? '其他场景',
            },
            { title: '匹配条件摘要', dataIndex: 'condition_summary', width: 280, ellipsis: true },
            {
              title: '绑定模板',
              width: 200,
              render: (_, row) => (
                <Space size={4} wrap>
                  <span>{row.template_name}</span>
                  {row.template_current_version_no && (
                    <Tag color="blue">{`v${row.template_current_version_no}`}</Tag>
                  )}
                </Space>
              ),
            },
            {
              title: '触发方式',
              width: 155,
              render: (_, row) => {
                const meta = TRIGGER_LABELS[row.trigger_mode] ?? {
                  label: row.trigger_mode,
                  color: 'default',
                };
                return <Tag color={meta.color}>{meta.label}</Tag>;
              },
            },
            {
              title: '状态',
              width: 130,
              render: (_, row) => (
                <Space size={4} wrap>
                  <Tag color={row.is_enabled ? 'success' : 'default'}>
                    {row.is_enabled ? '已启用' : '已停用'}
                  </Tag>
                  {row.shadow_warnings.length > 0 && <Tag color="warning">被宽规则遮蔽</Tag>}
                </Space>
              ),
            },
            {
              title: '更新时间',
              width: 165,
              render: (_, row) => formatDateTime(row.updated_at),
            },
            ...(canManage
              ? [
                  {
                    title: '操作',
                    key: 'actions',
                    fixed: 'right' as const,
                    width: 140,
                    render: (_: unknown, row: ContractDispatchRuleItem) => (
                      <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                        <Button type="link" size="small" onClick={() => openEditModal(row)}>
                          编辑
                        </Button>
                        <Button
                          type="link"
                          size="small"
                          danger={row.is_enabled}
                          loading={toggleMut.pending}
                          onClick={() => void handleToggle(row)}
                        >
                          {row.is_enabled ? '停用' : '启用'}
                        </Button>
                      </div>
                    ),
                  },
                ]
              : []),
          ]}
        />
      )}

      {/* 新建 / 编辑发送规则弹窗 */}
      <Modal
        open={editOpen}
        destroyOnHidden
        title={editingRule ? `编辑发送规则：${editingRule.name}` : '新建合同发送规则'}
        width={720}
        onCancel={() => setEditOpen(false)}
        footer={
          <Space>
            <Button onClick={() => setEditOpen(false)}>取消</Button>
            <Button type="primary" loading={saveMut.pending} onClick={() => void handleSaveRule()}>
              保存规则
            </Button>
          </Space>
        }
      >
        <Form form={form} layout="vertical">
          <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr 1fr', gap: 12 }}>
            <Form.Item
              label="规则名称"
              name="name"
              rules={[{ required: true, whitespace: true, message: '请输入规则名称' }]}
            >
              <Input placeholder="例如 重庆沐晨-全职研发月薪劳动合同" />
            </Form.Item>
            <Form.Item label="适用场景" name="scene" rules={[{ required: true }]}>
              <Select options={SCENE_OPTIONS} />
            </Form.Item>
            <Form.Item
              label="优先级"
              name="priority"
              rules={[{ required: true }]}
              extra="数值越小越优先"
            >
              <InputNumber min={1} max={999999} style={{ width: '100%' }} />
            </Form.Item>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Form.Item
              label="绑定合同模板"
              name="template_id"
              rules={[{ required: true, message: '请选择合同模板' }]}
            >
              <Select
                placeholder="仅已发布模板可启用"
                options={(data?.template_options ?? []).map(t => {
                  const statusLabel =
                    t.extra === 'PUBLISHED'
                      ? '已发布'
                      : t.extra === 'DRAFT'
                        ? '草稿'
                        : t.extra === 'DISABLED'
                          ? '已停用'
                          : t.extra;
                  return {
                    value: t.id,
                    label: `${t.name}（${t.code} / ${statusLabel}）`,
                  };
                })}
              />
            </Form.Item>
            <Form.Item
              label="触发方式"
              name="trigger_mode"
              rules={[{ required: true }]}
              extra={
                canAutoDispatch
                  ? '当前为全职/实习生入职或续签规则，可选择自动发送或人工预览确认。'
                  : '仅当场景为「入职/续签」且用工类型限定为全职、在校实习生或往届实习生时才可选自动发送，其余场景固定人工预览确认。'
              }
            >
              <Select
                aria-label="触发方式"
                options={[
                  { value: 'MANUAL_CONFIRM', label: '人工预览确认发送（推荐）' },
                  {
                    value: 'AUTO_DISPATCH',
                    label: '自动发送（入职/续签）',
                    disabled: !canAutoDispatch,
                  },
                ]}
              />
            </Form.Item>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Form.Item label="签约公司主体（留空不限）" name="company_ids">
              <Select
                mode="multiple"
                allowClear
                placeholder="不限公司"
                options={(data?.company_options ?? []).map(c => ({ value: c.id, label: c.name }))}
              />
            </Form.Item>
            <Form.Item label="用工类型（留空不限）" name="employment_types">
              <Select
                mode="multiple"
                allowClear
                placeholder="不限用工类型"
                options={(data?.employment_type_options ?? []).map(o => ({
                  value: o.value,
                  label: o.label,
                }))}
              />
            </Form.Item>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Form.Item label="部门（含子部门，留空不限）" name="department_ids">
              <Select
                mode="multiple"
                allowClear
                placeholder="不限部门"
                options={(data?.department_options ?? []).map(d => ({ value: d.id, label: d.name }))}
              />
            </Form.Item>
            <Form.Item label="经理/指定岗位（留空不限）" name="position_ids">
              <Select
                mode="multiple"
                allowClear
                placeholder="不限岗位"
                options={(data?.position_options ?? []).map(p => ({ value: p.id, label: p.name }))}
              />
            </Form.Item>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr 1fr 1fr', gap: 12 }}>
            <Form.Item label="岗位关键词（逗号分隔）" name="position_keywords_text">
              <Input placeholder="例如 经理, 质检" />
            </Form.Item>
            <Form.Item label="计薪方式" name="pay_unit">
              <Select options={PAY_UNIT_OPTIONS} />
            </Form.Item>
            <Form.Item label="薪资下限（含）" name="salary_min">
              <InputNumber min={0} style={{ width: '100%' }} placeholder="不限" />
            </Form.Item>
            <Form.Item label="薪资上限（含）" name="salary_max">
              <InputNumber min={0} style={{ width: '100%' }} placeholder="不限" />
            </Form.Item>
          </div>
          <Form.Item
            label="保存后立即启用（须绑定已发布模板且无同优先级冲突）"
            name="is_enabled"
            valuePropName="checked"
          >
            <Switch />
          </Form.Item>
        </Form>
        {saveMut.error && <Alert type="error" showIcon title={saveMut.error.message} />}
      </Modal>

      {/* 模拟匹配测试抽屉 */}
      <Drawer
        open={simOpen}
        title="合同发送规则模拟匹配测试"
        size="large"
        onClose={() => setSimOpen(false)}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <Alert
            type="info"
            showIcon
            title="模拟匹配仅用于验证规则命中路径，不会创建任何合同或签署任务。"
          />
          <Form form={simForm} layout="vertical">
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
              <Form.Item label="模拟场景" name="scene" rules={[{ required: true }]}>
                <Select options={SCENE_OPTIONS} />
              </Form.Item>
              <Form.Item label="签约公司主体" name="company_id">
                <Select
                  allowClear
                  placeholder="可选"
                  options={(data?.company_options ?? []).map(c => ({ value: c.id, label: c.name }))}
                />
              </Form.Item>
              <Form.Item label="用工类型" name="employment_type">
                <Select
                  allowClear
                  placeholder="可选"
                  options={(data?.employment_type_options ?? []).map(o => ({
                    value: o.value,
                    label: o.label,
                  }))}
                />
              </Form.Item>
              <Form.Item label="所属部门" name="department_id">
                <Select
                  allowClear
                  placeholder="可选"
                  options={(data?.department_options ?? []).map(d => ({ value: d.id, label: d.name }))}
                />
              </Form.Item>
              <Form.Item label="岗位" name="position_id">
                <Select
                  allowClear
                  placeholder="可选"
                  options={(data?.position_options ?? []).map(p => ({ value: p.id, label: p.name }))}
                />
              </Form.Item>
              <Form.Item label="岗位名称关键词" name="position_name">
                <Input placeholder="可选，如 项目经理" />
              </Form.Item>
              <Form.Item label="计薪方式" name="pay_unit">
                <Select options={PAY_UNIT_OPTIONS} />
              </Form.Item>
              <Form.Item label="基数薪资金额" name="salary_amount">
                <InputNumber min={0} style={{ width: '100%' }} placeholder="如 8500" />
              </Form.Item>
            </div>
            <Button type="primary" loading={simMut.pending} onClick={() => void handleSimulate()}>
              开始模拟匹配
            </Button>
          </Form>

          {simMut.error && <Alert type="error" showIcon title={simMut.error.message} />}

          {simResult && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <Alert
                type={simResult.matched ? 'success' : 'warning'}
                showIcon
                title={
                  simResult.matched
                    ? `已命中规则：${simResult.matched_rule_name}`
                    : '未命中任何已启用规则'
                }
                description={
                  simResult.matched
                    ? `锁定模板：${simResult.locked_template_name}（${simResult.locked_template_code} · v${simResult.locked_template_version_no ?? ''}），触发方式：${TRIGGER_LABELS[simResult.trigger_mode || '']?.label ?? simResult.trigger_mode}`
                    : '当前条件下无匹配规则，实际发单时将转入待核对，不会误发其他模板。'
                }
              />
              {simResult.shadow_warnings.length > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  title="当前场景存在宽规则遮蔽"
                  description={simResult.shadow_warnings.map(w => w.message).join('；')}
                />
              )}
              <div>
                <Typography.Title level={5} style={{ marginTop: 0 }}>
                  全量候选规则评估路径（按优先级升序）
                </Typography.Title>
                <Table
                  rowKey="rule_id"
                  size="small"
                  pagination={false}
                  scroll={{ x: 'max-content' }}
                  dataSource={simResult.candidates}
                  columns={[
                    { title: '优先级', dataIndex: 'priority', width: 75 },
                    { title: '规则名称', dataIndex: 'rule_name', width: 180 },
                    { title: '模板', dataIndex: 'template_name', width: 160 },
                    {
                      title: '结果',
                      width: 110,
                      render: (_, row) =>
                        row.selected ? (
                          <Tag color="green">最终命中</Tag>
                        ) : row.matched ? (
                          <Tag color="blue">符合(被优先命中)</Tag>
                        ) : (
                          <Tag>未命中</Tag>
                        ),
                    },
                    {
                      title: '判定明细',
                      render: (_, row) => row.reasons.join('；'),
                    },
                  ]}
                />
              </div>
            </div>
          )}
        </div>
      </Drawer>
    </div>
  );
}
