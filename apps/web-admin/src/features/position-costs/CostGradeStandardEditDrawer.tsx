import { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Drawer,
  Form,
  Input,
  InputNumber,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import { ApiError } from '../projects/api';
import {
  costGradeCenterApi,
  GRADE_BAND_LABELS,
  validateGradeBandsContinuity,
  type CostGradeStandardDraftItemIn,
  type CostGradeStandardItemOut,
} from './costGradeCenterApi';

interface CostGradeStandardEditDrawerProps {
  open: boolean;
  month: string;
  items: CostGradeStandardItemOut[];
  initialLabel?: string;
  initialMode?: 'metadata' | 'bands';
  canPublishReevaluation: boolean;
  onClose: () => void;
  onMetadataSaved: () => void;
  onRequestBandReevaluation: (draftStandards: CostGradeStandardDraftItemIn[]) => void;
}

interface BandEditRow {
  label: string;
  display_name: string;
  salary_lower: number | null;
  salary_upper: number | null;
  median_value: string | null;
  median_unit: 'MONTHLY' | 'DAILY';
  positioning: string;
  persona: string;
}

export function CostGradeStandardEditDrawer(props: CostGradeStandardEditDrawerProps) {
  if (!props.open) return null;
  const resetKey = `${props.month}:${props.initialLabel ?? ''}:${props.initialMode ?? 'metadata'}`;
  return <CostGradeStandardEditDrawerBody key={resetKey} {...props} />;
}

function CostGradeStandardEditDrawerBody({
  open,
  month,
  items,
  initialLabel,
  initialMode = 'metadata',
  canPublishReevaluation,
  onClose,
  onMetadataSaved,
  onRequestBandReevaluation,
}: CostGradeStandardEditDrawerProps) {
  const [activeTab, setActiveTab] = useState<'metadata' | 'bands'>(initialMode);
  const [selectedLabel, setSelectedLabel] = useState<string>(initialLabel ?? items[0]?.label ?? 'L0');
  const [metaForm] = Form.useForm();
  const [metaSaving, setMetaSaving] = useState(false);
  const [metaError, setMetaError] = useState<{ status?: number; message: string } | null>(null);

  const [bandRows, setBandRows] = useState<BandEditRow[]>(() =>
    GRADE_BAND_LABELS.map(label => {
      const src = items.find(i => i.label === label);
      return {
        label,
        display_name: src?.display_name ?? label,
        salary_lower: src?.salary_lower ?? null,
        salary_upper: src?.salary_upper ?? null,
        median_value: src?.median_value ?? null,
        median_unit: (src?.median_unit === 'DAILY' ? 'DAILY' : 'MONTHLY') as 'MONTHLY' | 'DAILY',
        positioning: src?.positioning ?? '',
        persona: src?.persona ?? '',
      };
    }),
  );

  const itemByLabel = useMemo(() => new Map(items.map(item => [item.label, item])), [items]);
  const selectedItem = itemByLabel.get(selectedLabel);

  useEffect(() => {
    if (!selectedItem) return;
    metaForm.setFieldsValue({
      display_name: selectedItem.display_name,
      median_value: selectedItem.median_value != null ? Number(selectedItem.median_value) : null,
      median_unit: selectedItem.median_unit === 'DAILY' ? 'DAILY' : 'MONTHLY',
      positioning: selectedItem.positioning,
      persona: selectedItem.persona,
    });
  }, [selectedItem, metaForm]);

  const bandErrors = useMemo(() => validateGradeBandsContinuity(bandRows), [bandRows]);

  const bandsChanged = useMemo(() => {
    return bandRows.some(row => {
      const orig = itemByLabel.get(row.label);
      return row.salary_lower !== (orig?.salary_lower ?? null) || row.salary_upper !== (orig?.salary_upper ?? null);
    });
  }, [bandRows, itemByLabel]);

  async function handleSaveMetadata() {
    if (!selectedItem) return;
    try {
      const values = await metaForm.validateFields();
      setMetaSaving(true);
      setMetaError(null);
      await costGradeCenterApi.updateStandardMetadata(selectedItem.label, {
        month,
        expected_version: selectedItem.standard_version,
        display_name: String(values.display_name ?? '').trim(),
        median_value: values.median_value != null ? Number(values.median_value).toFixed(2) : null,
        median_unit: values.median_unit,
        positioning: String(values.positioning ?? '').trim(),
        persona: String(values.persona ?? ''),
      });
      message.success(`已保存 ${selectedItem.label}（${month}）标准名称、中位值与人员画像`);
      onMetadataSaved();
      onClose();
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      const status = err instanceof ApiError ? err.status : undefined;
      setMetaError({ status, message: err instanceof Error ? err.message : '保存标准失败，请稍后重试' });
    } finally {
      setMetaSaving(false);
    }
  }

  function updateBandCell(label: string, field: 'salary_lower' | 'salary_upper', value: number | null) {
    setBandRows(prev => prev.map(row => (row.label === label ? { ...row, [field]: value } : row)));
  }

  function handleLaunchBandPreview() {
    if (bandErrors.size > 0 || !bandsChanged) return;
    const draftStandards: CostGradeStandardDraftItemIn[] = bandRows.map(row => ({
      label: row.label,
      display_name: row.display_name,
      salary_lower: row.salary_lower,
      salary_upper: row.salary_upper,
      median_value: row.median_value,
      median_unit: row.median_unit,
      positioning: row.positioning,
      persona: row.persona,
    }));
    onRequestBandReevaluation(draftStandards);
  }

  const isStale409 = metaError?.status === 409;

  return (
    <Drawer
      open={open}
      title={`维护成本等级区间与标准 · ${month}`}
      size="large"
      styles={{ wrapper: { width: 920, maxWidth: '95vw' } }}
      mask={{ closable: false }}
      closable={!metaSaving}
      keyboard={!metaSaving}
      onClose={() => {
        if (!metaSaving) onClose();
      }}
      footer={
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
          <Typography.Text type="secondary">
            {activeTab === 'metadata'
              ? '仅修改名称、中位值、级档定位或人员画像将直接保存生效，不会触发人员批量重评。'
              : '修改 L0–L8 薪资上下限必须通过连续性校验并经试算预览二次确认后方可发布生效。'}
          </Typography.Text>
          <Space>
            <Button onClick={onClose} disabled={metaSaving}>
              取消
            </Button>
            {activeTab === 'metadata' ? (
              <Button type="primary" loading={metaSaving} disabled={isStale409} onClick={() => void handleSaveMetadata()}>
                保存标准与画像
              </Button>
            ) : (
              <Button
                type="primary"
                disabled={bandErrors.size > 0 || !bandsChanged || !canPublishReevaluation}
                onClick={handleLaunchBandPreview}
              >
                试算影响并发布
              </Button>
            )}
          </Space>
        </div>
      }
    >
      <Tabs
        activeKey={activeTab}
        onChange={key => setActiveTab(key as 'metadata' | 'bands')}
        items={[
          {
            key: 'metadata',
            label: '名称、中位值与人员画像',
            children: (
              <Space orientation="vertical" size={16} style={{ width: '100%' }}>
                <Space align="center" wrap>
                  <Typography.Text strong>选择维护级别：</Typography.Text>
                  <Select
                    aria-label="选择维护级别"
                    style={{ width: 240 }}
                    value={selectedLabel}
                    onChange={val => {
                      setSelectedLabel(val);
                      setMetaError(null);
                    }}
                    options={items.map(item => ({
                      value: item.label,
                      label: `${item.label}（${item.display_name}）`,
                    }))}
                  />
                  {selectedItem && (
                    <Tag color={selectedItem.standard_effective_month === month ? 'blue' : 'default'}>
                      {selectedItem.standard_effective_month === month
                        ? '本月独立版本'
                        : `当前沿用自 ${selectedItem.standard_effective_month}`}
                    </Tag>
                  )}
                </Space>

                {metaError && (
                  <Alert
                    type="error"
                    showIcon
                    title={metaError.message}
                    action={
                      isStale409 && (
                        <Button
                          size="small"
                          onClick={() => {
                            onMetadataSaved();
                            onClose();
                          }}
                        >
                          刷新最新标准
                        </Button>
                      )
                    }
                  />
                )}

                <Form form={metaForm} layout="vertical" disabled={metaSaving || isStale409}>
                  <Form.Item
                    name="display_name"
                    label="名称"
                    rules={[
                      { required: true, whitespace: true, message: '请输入级别中文名称' },
                      { max: 32, message: '名称最长 32 字' },
                    ]}
                  >
                    <Input maxLength={32} placeholder="请输入级别中文称谓，例如：中高级" />
                  </Form.Item>

                  <Space size={16} wrap align="start">
                    <Form.Item name="median_value" label="中位值（成本取值，选填）">
                      <InputNumber
                        min={0.01}
                        precision={2}
                        style={{ width: 200 }}
                        placeholder="请输入大于 0 的中位值（最多两位小数）"
                      />
                    </Form.Item>
                    <Form.Item name="median_unit" label="中位值单位">
                      <Select
                        style={{ width: 140 }}
                        placeholder="请选择单位"
                        options={[
                          { value: 'MONTHLY', label: '元/月' },
                          { value: 'DAILY', label: '元/天' },
                        ]}
                      />
                    </Form.Item>
                  </Space>

                  <Form.Item
                    name="positioning"
                    label="级档定位（能力标准）"
                    rules={[{ max: 128, message: '级档定位最长 128 字' }]}
                  >
                    <Input maxLength={128} placeholder="请输入该档能力定位摘要，例如：稳定产出+跨项目支援" />
                  </Form.Item>

                  <Form.Item
                    name="persona"
                    label="人员画像（支持多行长文本，上限 4000 字）"
                    rules={[{ max: 4000, message: '人员画像最长 4000 字' }]}
                  >
                    <Input.TextArea
                      rows={10}
                      maxLength={4000}
                      showCount
                      placeholder="请输入学历、年限、专项能力及特批边界说明（保留换行结构）"
                    />
                  </Form.Item>
                </Form>
              </Space>
            ),
          },
          {
            key: 'bands',
            label: 'L0–L8 薪资区间改版',
            children: (
              <Space orientation="vertical" size={14} style={{ width: '100%' }}>
                <Alert
                  type="info"
                  showIcon
                  title="左开右闭连续区间规则"
                  description="界面维护整数「薪资下限 / 薪资上限」，须满足相邻两档连续（L{k} 下限 = L{k-1} 上限 + 1），严禁断档或重叠。实际定级时低于 L0 下限兜底归 L0，高于 L8 上限封顶归 L8。"
                />
                {!canPublishReevaluation && (
                  <Alert
                    type="warning"
                    showIcon
                    title="当前账号未获「发布改版并触发全员批量重评」权限，仅可校验区间，无法发起试算与发布。"
                  />
                )}
                {bandErrors.size > 0 && (
                  <Alert
                    type="error"
                    showIcon
                    title={`存在 ${bandErrors.size} 处区间连续性冲突，请修正后重试`}
                    description={
                      <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
                        {[...bandErrors.values()].map(msg => (
                          <li key={msg}>{msg}</li>
                        ))}
                      </ul>
                    }
                  />
                )}
                <Table<BandEditRow>
                  rowKey="label"
                  bordered
                  size="small"
                  pagination={false}
                  dataSource={bandRows}
                  scroll={{ x: 740 }}
                  rowClassName={row => (bandErrors.has(row.label) ? 'cost-grade-band-error-row' : '')}
                  columns={[
                    {
                      title: '成本级别',
                      dataIndex: 'label',
                      width: 90,
                      render: (val: string) => (
                        <Typography.Text strong type={bandErrors.has(val) ? 'danger' : undefined}>
                          {val}
                        </Typography.Text>
                      ),
                    },
                    { title: '名称', dataIndex: 'display_name', width: 110 },
                    {
                      title: '薪资下限（元/月）',
                      key: 'salary_lower',
                      width: 180,
                      render: (_, row) => (
                        <InputNumber
                          aria-label={`${row.label}薪资下限`}
                          status={bandErrors.has(row.label) ? 'error' : undefined}
                          min={1}
                          precision={0}
                          style={{ width: '100%' }}
                          placeholder="正整数"
                          value={row.salary_lower}
                          onChange={val => updateBandCell(row.label, 'salary_lower', typeof val === 'number' ? val : null)}
                        />
                      ),
                    },
                    {
                      title: '薪资上限（元/月）',
                      key: 'salary_upper',
                      width: 180,
                      render: (_, row) => (
                        <InputNumber
                          aria-label={`${row.label}薪资上限`}
                          status={bandErrors.has(row.label) ? 'error' : undefined}
                          min={1}
                          precision={0}
                          style={{ width: '100%' }}
                          placeholder="正整数"
                          value={row.salary_upper}
                          onChange={val => updateBandCell(row.label, 'salary_upper', typeof val === 'number' ? val : null)}
                        />
                      ),
                    },
                    {
                      title: '校验状态',
                      key: 'check',
                      render: (_, row) => {
                        const err = bandErrors.get(row.label);
                        if (err) return <Typography.Text type="danger">{err}</Typography.Text>;
                        const orig = itemByLabel.get(row.label);
                        const changed =
                          row.salary_lower !== (orig?.salary_lower ?? null) ||
                          row.salary_upper !== (orig?.salary_upper ?? null);
                        return changed ? <Tag color="blue">已修改</Tag> : <Tag color="green">连续正常</Tag>;
                      },
                    },
                  ]}
                />
              </Space>
            ),
          },
        ]}
      />
    </Drawer>
  );
}
