import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  TreeSelect,
  Typography,
  type TableColumnsType,
} from 'antd';
import dayjs from 'dayjs';
import { FilterPanel, MonthInput } from '@mmos/ui';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import {
  costGradeCenterApi,
  INTERN_TARGET_LABELS,
  LOCATION_MODE_LABELS,
  MANAGEMENT_TARGET_LABELS,
  type CostGradeDeliveryDeptIn,
  type CostGradePositionMappingIn,
  type CostGradePositionMappingOut,
  type OrganizationOut,
  type PositionOut,
} from './costGradeCenterApi';
import { CostGradeReevaluationModal } from './CostGradeReevaluationModal';

interface DeptDraft {
  organization_id: number;
  organization_name: string;
  include_descendants: boolean;
}

interface MappingDraft {
  key: string;
  position_id: number;
  position_name: string;
  position_code: string;
  department_id: number | null;
  department_name: string;
  path_type: 'FIXED_MANAGEMENT' | 'DELIVERY_INTERN';
  target_label: string;
  location_mode: 'ANY' | 'ONLINE' | 'OFFLINE';
  is_active: boolean;
  isSaved: boolean;
}

interface TreeNode {
  value: number;
  title: string;
  children?: TreeNode[];
}

function buildOrgTree(orgs: OrganizationOut[]): TreeNode[] {
  const byParent = new Map<number | null, OrganizationOut[]>();
  const idSet = new Set(orgs.map(o => o.organization_id));
  for (const org of orgs) {
    const parentKey = org.parent_id != null && idSet.has(org.parent_id) ? org.parent_id : null;
    const list = byParent.get(parentKey) ?? [];
    list.push(org);
    byParent.set(parentKey, list);
  }
  const makeNodes = (parentId: number | null): TreeNode[] =>
    (byParent.get(parentId) ?? [])
      .slice()
      .sort((a, b) => a.sort_order - b.sort_order || a.organization_id - b.organization_id)
      .map(org => {
        const children = makeNodes(org.organization_id);
        return {
          value: org.organization_id,
          title: org.organization_name,
          ...(children.length > 0 ? { children } : {}),
        };
      });
  return makeNodes(null);
}

export function CostGradeMappingsTab({
  month,
  onMonthChange,
  canViewSalary,
  canPublishReevaluation,
}: {
  month?: string;
  onMonthChange: (nextMonth: string) => void;
  canViewSalary: boolean;
  canPublishReevaluation: boolean;
}) {
  const state = useResource(
    useCallback((signal: AbortSignal) => costGradeCenterApi.mappings(month, signal), [month]),
    { refreshOnPermissionsChanged: true },
  );
  const data = state.data;
  const effectiveMonth = month ?? data?.month ?? '2026-12';

  const [editing, setEditing] = useState(false);
  const [departments, setDepartments] = useState<OrganizationOut[]>([]);
  const [positions, setPositions] = useState<PositionOut[]>([]);
  const [orgOptionsWarning, setOrgOptionsWarning] = useState<string | null>(null);

  const [deptDrafts, setDeptDrafts] = useState<DeptDraft[]>([]);
  const [mappingDrafts, setMappingDrafts] = useState<MappingDraft[]>([]);
  const [validating, setValidating] = useState(false);
  const [validateError, setValidateError] = useState<string | null>(null);

  const [addModal, setAddModal] = useState<'FIXED_MANAGEMENT' | 'DELIVERY_INTERN' | null>(null);
  const [addPosId, setAddPosId] = useState<number | undefined>(undefined);
  const [addTargetLabel, setAddTargetLabel] = useState<string | undefined>(undefined);
  const [addLocationMode, setAddLocationMode] = useState<'ANY' | 'ONLINE' | 'OFFLINE'>('ANY');

  const [reevalOpen, setReevalOpen] = useState(false);
  const [validatedDraft, setValidatedDraft] = useState<{
    delivery_departments: CostGradeDeliveryDeptIn[];
    mappings: CostGradePositionMappingIn[];
  } | null>(null);

  useEffect(() => {
    if (!editing || !data?.can_edit) return;
    const controller = new AbortController();
    Promise.allSettled([
      costGradeCenterApi.departmentsOptional(controller.signal),
      costGradeCenterApi.positionsOptional(controller.signal),
    ]).then(([deptRes, posRes]) => {
      if (controller.signal.aborted) return;
      const warnings: string[] = [];
      if (deptRes.status === 'fulfilled') {
        setDepartments(deptRes.value.filter(d => d.status === 'ACTIVE'));
      } else {
        warnings.push('部门列表');
      }
      if (posRes.status === 'fulfilled') {
        setPositions(posRes.value.filter(p => p.status === 'ACTIVE'));
      } else {
        warnings.push('岗位列表');
      }
      setOrgOptionsWarning(
        warnings.length > 0
          ? `当前账号暂无法读取组织架构${warnings.join('与')}，仅可调整已配置的记录；如需新增请联系管理员授予组织查看权限。`
          : null,
      );
    });
    return () => controller.abort();
  }, [editing, data?.can_edit]);

  const defaultDeliveryDepts = useMemo(
    () => data?.default_delivery_departments ?? [],
    [data?.default_delivery_departments],
  );

  const orgTreeData = useMemo(() => {
    const knownIds = new Set(departments.map(d => d.organization_id));
    const merged: OrganizationOut[] = [...departments];
    for (const d of [...deptDrafts, ...defaultDeliveryDepts]) {
      if (!knownIds.has(d.organization_id)) {
        knownIds.add(d.organization_id);
        merged.push({
          organization_id: d.organization_id,
          organization_name: d.organization_name,
          organization_code: '',
          organization_type: 'DEPARTMENT',
          company_id: null,
          parent_id: null,
          remarks: '',
          sort_order: 9999,
          status: 'ACTIVE',
          version: 1,
        } as OrganizationOut);
      }
    }
    return buildOrgTree(merged);
  }, [departments, deptDrafts, defaultDeliveryDepts]);

  const deptNameById = useMemo(() => {
    const map = new Map<number, string>();
    for (const d of departments) map.set(d.organization_id, d.organization_name);
    for (const d of [...deptDrafts, ...defaultDeliveryDepts]) {
      if (!map.has(d.organization_id)) map.set(d.organization_id, d.organization_name);
    }
    return map;
  }, [departments, deptDrafts, defaultDeliveryDepts]);

  const positionOptions = useMemo(
    () =>
      positions.map(pos => ({
        value: pos.position_id,
        label: pos.department_name
          ? `${pos.position_name}（${pos.department_name} · ${pos.position_code}）`
          : `${pos.position_name}（${pos.position_code}）`,
        pos,
      })),
    [positions],
  );

  function startEditing() {
    if (!data) return;
    setValidateError(null);
    setDeptDrafts(
      data.delivery_departments.map(d => ({
        organization_id: d.organization_id,
        organization_name: d.organization_name,
        include_descendants: d.include_descendants,
      })),
    );
    setMappingDrafts(
      data.mappings
        .filter(m => m.path_type === 'FIXED_MANAGEMENT' || m.path_type === 'DELIVERY_INTERN')
        .map(m => ({
          key: `${m.position_id}:${m.path_type}`,
          position_id: m.position_id,
          position_name: m.position_name,
          position_code: m.position_code,
          department_id: m.department_id ?? null,
          department_name: m.department_name,
          path_type: m.path_type as 'FIXED_MANAGEMENT' | 'DELIVERY_INTERN',
          target_label: m.target_label,
          location_mode: (m.location_mode === 'ONLINE' || m.location_mode === 'OFFLINE'
            ? m.location_mode
            : 'ANY') as 'ANY' | 'ONLINE' | 'OFFLINE',
          is_active: m.is_active,
          isSaved: true,
        })),
    );
    setEditing(true);
  }

  function handleSelectDepts(ids: number[]) {
    const existing = new Map(deptDrafts.map(d => [d.organization_id, d]));
    setDeptDrafts(
      ids.map(id => {
        const prev = existing.get(id);
        return (
          prev ?? {
            organization_id: id,
            organization_name: deptNameById.get(id) ?? `部门 #${id}`,
            include_descendants: true,
          }
        );
      }),
    );
  }

  function openAddMapping(pathType: 'FIXED_MANAGEMENT' | 'DELIVERY_INTERN') {
    setAddModal(pathType);
    setAddPosId(undefined);
    setAddTargetLabel(pathType === 'FIXED_MANAGEMENT' ? 'PM' : '线上实习生');
    setAddLocationMode(pathType === 'DELIVERY_INTERN' ? 'ONLINE' : 'ANY');
  }

  function confirmAddMapping() {
    if (!addModal || !addPosId || !addTargetLabel) return;
    const matched = positions.find(p => p.position_id === addPosId);
    const nextRow: MappingDraft = {
      key: `${addPosId}:${addModal}:${Date.now()}`,
      position_id: addPosId,
      position_name: matched?.position_name ?? `岗位 #${addPosId}`,
      position_code: matched?.position_code ?? '',
      department_id: matched?.department_id ?? matched?.organization_id ?? null,
      department_name: matched?.department_name ?? '—',
      path_type: addModal,
      target_label: addTargetLabel,
      location_mode: addModal === 'DELIVERY_INTERN' ? addLocationMode : 'ANY',
      is_active: true,
      isSaved: false,
    };
    setMappingDrafts(prev => [...prev, nextRow]);
    setAddModal(null);
  }

  async function handleValidateAndPreview() {
    setValidating(true);
    setValidateError(null);
    const delivery_departments: CostGradeDeliveryDeptIn[] = deptDrafts.map(d => ({
      organization_id: d.organization_id,
      include_descendants: d.include_descendants,
    }));
    const mappings: CostGradePositionMappingIn[] = mappingDrafts.map(m => ({
      position_id: m.position_id,
      path_type: m.path_type,
      target_label: m.target_label,
      location_mode: m.path_type === 'DELIVERY_INTERN' ? m.location_mode : 'ANY',
      is_active: m.is_active,
    }));
    try {
      await costGradeCenterApi.validateMappings({
        month: effectiveMonth,
        delivery_departments,
        mappings,
      });
      setValidatedDraft({ delivery_departments, mappings });
      setReevalOpen(true);
    } catch (err) {
      setValidateError(err instanceof Error ? err.message : '岗位映射校验未通过，请检查后重试');
    } finally {
      setValidating(false);
    }
  }

  if (!data) {
    return <ResourceState error={state.error} reload={state.reload} />;
  }

  const fixedRows: Array<CostGradePositionMappingOut | MappingDraft> = editing
    ? mappingDrafts.filter(m => m.path_type === 'FIXED_MANAGEMENT')
    : data.mappings.filter(m => m.path_type === 'FIXED_MANAGEMENT');

  const internRows: Array<CostGradePositionMappingOut | MappingDraft> = editing
    ? mappingDrafts.filter(m => m.path_type === 'DELIVERY_INTERN')
    : data.mappings.filter(m => m.path_type === 'DELIVERY_INTERN');

  const updateDraftMapping = (key: string, patch: Partial<MappingDraft>) => {
    setMappingDrafts(prev => prev.map(row => (row.key === key ? { ...row, ...patch } : row)));
  };

  const removeDraftMapping = (key: string) => {
    setMappingDrafts(prev => prev.filter(row => row.key !== key));
  };

  const buildMappingColumns = (
    pathType: 'FIXED_MANAGEMENT' | 'DELIVERY_INTERN',
  ): TableColumnsType<CostGradePositionMappingOut | MappingDraft> => [
    {
      title: '映射岗位',
      key: 'position',
      width: 240,
      render: (_, row) => (
        <Space orientation="vertical" size={0}>
          <Typography.Text strong>{row.position_name}</Typography.Text>
          {row.position_code && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {row.position_code}
            </Typography.Text>
          )}
        </Space>
      ),
    },
    {
      title: '所属部门',
      dataIndex: 'department_name',
      width: 180,
      render: (val: string) => val || '—',
    },
    {
      title: '目标成本级别',
      dataIndex: 'target_label',
      width: 180,
      render: (val: string, row) =>
        editing && 'key' in row ? (
          <Select
            aria-label={`${row.position_name}目标成本级别`}
            style={{ width: 156 }}
            value={val}
            onChange={next => updateDraftMapping(row.key, { target_label: next })}
            options={(pathType === 'FIXED_MANAGEMENT' ? MANAGEMENT_TARGET_LABELS : INTERN_TARGET_LABELS).map(lbl => ({
              value: lbl,
              label: lbl,
            }))}
          />
        ) : (
          <Tag color={pathType === 'FIXED_MANAGEMENT' ? 'blue' : 'cyan'}>{val}</Tag>
        ),
    },
    ...(pathType === 'DELIVERY_INTERN'
      ? [
          {
            title: '线上/线下地点约束',
            dataIndex: 'location_mode',
            width: 160,
            render: (val: string, row: CostGradePositionMappingOut | MappingDraft) =>
              editing && 'key' in row ? (
                <Select
                  aria-label={`${row.position_name}地点约束`}
                  style={{ width: 136 }}
                  value={val}
                  onChange={next =>
                    updateDraftMapping(row.key, { location_mode: next as 'ANY' | 'ONLINE' | 'OFFLINE' })
                  }
                  options={[
                    { value: 'ONLINE', label: '仅线上地点' },
                    { value: 'OFFLINE', label: '仅线下地点' },
                    { value: 'ANY', label: '不限地点' },
                  ]}
                />
              ) : (
                <Tag>{LOCATION_MODE_LABELS[val] ?? '不限地点'}</Tag>
              ),
          },
        ]
      : []),
    {
      title: '启用状态',
      dataIndex: 'is_active',
      width: 110,
      render: (val: boolean, row) =>
        editing && 'key' in row ? (
          <Switch
            aria-label={`${row.position_name}启用状态`}
            checked={val}
            checkedChildren="启用"
            unCheckedChildren="停用"
            onChange={checked => updateDraftMapping(row.key, { is_active: checked })}
          />
        ) : (
          <Tag color={val ? 'green' : 'default'}>{val ? '启用' : '已停用'}</Tag>
        ),
    },
    ...(editing
      ? [
          {
            title: '操作',
            key: 'actions',
            width: 110,
            render: (_: unknown, row: CostGradePositionMappingOut | MappingDraft) =>
              'key' in row ? (
                row.isSaved ? (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    用开关停用
                  </Typography.Text>
                ) : (
                  <Button type="link" size="small" danger onClick={() => removeDraftMapping(row.key)}>
                    移除
                  </Button>
                )
              ) : null,
          },
        ]
      : []),
  ];

  const canEdit = data.can_edit;
  const isUsingDefaultScope = !data.scope_effective_month;
  const isDeptDraftDifferentFromDefault = (() => {
    if (!editing || defaultDeliveryDepts.length === 0) return false;
    if (deptDrafts.length !== defaultDeliveryDepts.length) return true;
    const sortedDraft = [...deptDrafts].sort((a, b) => a.organization_id - b.organization_id);
    const sortedDefault = [...defaultDeliveryDepts].sort((a, b) => a.organization_id - b.organization_id);
    return sortedDraft.some(
      (d, idx) =>
        d.organization_id !== sortedDefault[idx].organization_id ||
        d.include_descendants !== sortedDefault[idx].include_descendants,
    );
  })();

  function restoreDefaultScopeDraft() {
    if (defaultDeliveryDepts.length === 0) return;
    setDeptDrafts(
      defaultDeliveryDepts.map(d => ({
        organization_id: d.organization_id,
        organization_name: d.organization_name,
        include_descendants: d.include_descendants,
      })),
    );
  }

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <FilterPanel>
        <label htmlFor="mapping-month">生效月份</label>
        <MonthInput
          id="mapping-month"
          minDate={dayjs('2026-12-01')}
          allowClear={false}
          disabled={editing}
          value={effectiveMonth}
          onChange={val => {
            if (val) onMonthChange(val);
          }}
        />
        {isUsingDefaultScope ? (
          <Tag color="blue">当前范围：系统默认交付部门</Tag>
        ) : (
          <Tag color={data.scope_effective_month === effectiveMonth ? 'blue' : 'cyan'}>
            {data.scope_effective_month === effectiveMonth
              ? '本月生效'
              : `沿用自 ${data.scope_effective_month}`}
          </Tag>
        )}
        {editing && isDeptDraftDifferentFromDefault && (
          <Button size="small" onClick={restoreDefaultScopeDraft}>
            恢复默认范围
          </Button>
        )}
        {!canEdit && <Tag>只读查看</Tag>}
        {canEdit && !editing && (
          <Button type="primary" onClick={startEditing}>
            编辑映射配置
          </Button>
        )}
        {canEdit && editing && (
          <Space wrap>
            <Button
              type="primary"
              loading={validating}
              disabled={!canPublishReevaluation}
              onClick={() => void handleValidateAndPreview()}
            >
              试算影响并发布
            </Button>
            <Button
              disabled={validating}
              onClick={() => {
                setEditing(false);
                setValidateError(null);
              }}
            >
              取消编辑
            </Button>
          </Space>
        )}
      </FilterPanel>

      {editing && !canPublishReevaluation && (
        <Alert
          type="warning"
          showIcon
          title="当前账号未获「发布改版并触发全员批量重评」权限，无法提交发布映射变更。"
        />
      )}

      {orgOptionsWarning && editing && <Alert type="info" showIcon title={orgOptionsWarning} />}

      {validateError && <Alert type="error" showIcon title="岗位映射校验未通过" description={validateError} />}

      <Card
        size="small"
        title={
          <Space>
            <span>一、纳入成本分级的交付部门范围</span>
            <Typography.Text type="secondary" style={{ fontSize: 12, fontWeight: 'normal' }}>
              仅命中以下范围（含下级交付线）的在职人员参与成本分级；范围外全部视为职能部门豁免分级
            </Typography.Text>
          </Space>
        }
      >
        {editing ? (
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <TreeSelect
              aria-label="选择交付部门范围"
              multiple
              showSearch
              treeDefaultExpandAll
              treeNodeFilterProp="title"
              style={{ width: '100%' }}
              placeholder="请从组织架构树精确选择交付部门（禁止手工输入关键词）"
              treeData={orgTreeData}
              value={deptDrafts.map(d => d.organization_id)}
              onChange={ids => handleSelectDepts(ids as number[])}
            />
            {deptDrafts.length > 0 && (
              <Space wrap>
                {deptDrafts.map(d => (
                  <Tag key={d.organization_id} color="blue" style={{ padding: '4px 8px' }}>
                    <Space size={6}>
                      <span>{d.organization_name}</span>
                      <Switch
                        size="small"
                        checked={d.include_descendants}
                        checkedChildren="含下级"
                        unCheckedChildren="仅本级"
                        onChange={checked =>
                          setDeptDrafts(prev =>
                            prev.map(item =>
                              item.organization_id === d.organization_id
                                ? { ...item, include_descendants: checked }
                                : item,
                            ),
                          )
                        }
                      />
                    </Space>
                  </Tag>
                ))}
              </Space>
            )}
          </Space>
        ) : data.delivery_departments.length > 0 ? (
          <Space wrap>
            {data.delivery_departments.map(dept => (
              <Tag key={dept.organization_id} color="blue">
                {dept.organization_name}
                {dept.include_descendants ? '（含下级部门）' : '（仅本级）'}
              </Tag>
            ))}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              共覆盖 {data.expanded_department_ids.length} 个交付部门节点
            </Typography.Text>
          </Space>
        ) : (
          <Typography.Text type="secondary">尚未配置交付部门范围</Typography.Text>
        )}
      </Card>

      <Card
        size="small"
        title="二、项目管理固定档映射（PM / PA / QA）"
        extra={
          editing && canEdit ? (
            <Button size="small" type="primary" onClick={() => openAddMapping('FIXED_MANAGEMENT')}>
              新增项目管理岗位映射
            </Button>
          ) : null
        }
      >
        <Table<CostGradePositionMappingOut | MappingDraft>
          rowKey={row => ('key' in row ? row.key : String(row.id))}
          bordered
          size="small"
          pagination={false}
          dataSource={fixedRows}
          scroll={{ x: 760 }}
          locale={{ emptyText: '暂无项目管理固定档映射' }}
          columns={buildMappingColumns('FIXED_MANAGEMENT')}
        />
      </Card>

      <Card
        size="small"
        title="三、交付实习生 4 类岗位映射"
        extra={
          editing && canEdit ? (
            <Button size="small" type="primary" onClick={() => openAddMapping('DELIVERY_INTERN')}>
              新增交付实习生映射
            </Button>
          ) : null
        }
      >
        <Table<CostGradePositionMappingOut | MappingDraft>
          rowKey={row => ('key' in row ? row.key : String(row.id))}
          bordered
          size="small"
          pagination={false}
          dataSource={internRows}
          scroll={{ x: 920 }}
          locale={{ emptyText: '暂无交付实习生岗位映射' }}
          columns={buildMappingColumns('DELIVERY_INTERN')}
        />
        <Typography.Paragraph type="secondary" style={{ marginTop: 10, marginBottom: 0, fontSize: 12 }}>
          其余归属交付部门的正式全职专业序列岗位（如 AI训练与评测专员、工程师、专家、研究员、质检工程师等）默认按 100%×(P+A+M) 连续薪资区间自动落入 L0–L8，无需逐一映射。
        </Typography.Paragraph>
      </Card>

      <Modal
        open={Boolean(addModal)}
        title={addModal === 'FIXED_MANAGEMENT' ? '新增项目管理固定档映射' : '新增交付实习生映射'}
        okText="加入草案"
        cancelText="取消"
        mask={{ closable: false }}
        okButtonProps={{ disabled: !addPosId || !addTargetLabel }}
        onOk={confirmAddMapping}
        onCancel={() => setAddModal(null)}
        destroyOnHidden
      >
        <Space orientation="vertical" size={14} style={{ width: '100%' }}>
          <div>
            <Typography.Text strong>选择组织主库岗位（精确绑定岗位 ID）：</Typography.Text>
            <Select
              showSearch
              optionFilterProp="label"
              style={{ width: '100%', marginTop: 6 }}
              placeholder="搜索并精确选择组织主库岗位"
              value={addPosId}
              onChange={setAddPosId}
              options={positionOptions}
            />
          </div>
          <div>
            <Typography.Text strong>目标成本级别：</Typography.Text>
            <Select
              style={{ width: '100%', marginTop: 6 }}
              placeholder="请选择目标成本级别"
              value={addTargetLabel}
              onChange={setAddTargetLabel}
              options={(addModal === 'FIXED_MANAGEMENT' ? MANAGEMENT_TARGET_LABELS : INTERN_TARGET_LABELS).map(lbl => ({
                value: lbl,
                label: lbl,
              }))}
            />
          </div>
          {addModal === 'DELIVERY_INTERN' && (
            <div>
              <Typography.Text strong>线上/线下地点约束：</Typography.Text>
              <Select
                style={{ width: '100%', marginTop: 6 }}
                placeholder="请选择地点核验约束"
                value={addLocationMode}
                onChange={val => setAddLocationMode(val as 'ANY' | 'ONLINE' | 'OFFLINE')}
                options={[
                  { value: 'ONLINE', label: '仅线上地点（与工作地点双重核验）' },
                  { value: 'OFFLINE', label: '仅线下地点（与工作地点双重核验）' },
                  { value: 'ANY', label: '不限地点' },
                ]}
              />
            </div>
          )}
        </Space>
      </Modal>

      <CostGradeReevaluationModal
        open={reevalOpen}
        targetMonth={effectiveMonth}
        mode="RULE_CHANGE"
        draftDeliveryDepartments={validatedDraft?.delivery_departments}
        draftMappings={validatedDraft?.mappings}
        canViewSalary={canViewSalary}
        canPublish={canPublishReevaluation}
        onClose={() => setReevalOpen(false)}
        onPublished={() => {
          setEditing(false);
          state.reload();
        }}
      />
    </Space>
  );
}
