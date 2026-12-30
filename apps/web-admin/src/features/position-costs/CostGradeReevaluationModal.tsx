import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Drawer,
  Input,
  Modal,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Switch,
  Table,
  Tag,
  Typography,
  type TableColumnsType,
} from 'antd';
import { ApiError } from '../projects/api';
import {
  costGradeCenterApi,
  formatLabelWithStatus,
  formatMoneyDisplay,
  RECALC_STATUS_META,
  REEVAL_BATCH_MODE_LABELS,
  REEVAL_BATCH_STATUS_META,
  REEVAL_CHANGE_CATEGORY_META,
  type CostGradeDeliveryDeptIn,
  type CostGradePositionMappingIn,
  type CostGradeReevaluationBatchOut,
  type CostGradeReevaluationItemOut,
  type CostGradeStandardDraftItemIn,
} from './costGradeCenterApi';

export interface CostGradeReevaluationModalProps {
  open: boolean;
  targetMonth: string;
  mode: 'RULE_CHANGE' | 'CUTOVER_CALIBRATION';
  draftStandards?: CostGradeStandardDraftItemIn[] | null;
  draftDeliveryDepartments?: CostGradeDeliveryDeptIn[] | null;
  draftMappings?: CostGradePositionMappingIn[] | null;
  readOnlyBatchId?: number | null;
  canViewSalary: boolean;
  canPublish: boolean;
  onClose: () => void;
  onPublished?: (batch: CostGradeReevaluationBatchOut) => void;
}

const PAGE_SIZE = 20;

export function CostGradeReevaluationModal(props: CostGradeReevaluationModalProps) {
  if (!props.open) return null;
  const resetKey = `${props.targetMonth}:${props.mode}:${props.readOnlyBatchId ?? 'draft'}`;
  return <CostGradeReevaluationModalBody key={resetKey} {...props} />;
}

function CostGradeReevaluationModalBody({
  open,
  targetMonth,
  mode,
  draftStandards,
  draftDeliveryDepartments,
  draftMappings,
  readOnlyBatchId,
  canViewSalary,
  canPublish,
  onClose,
  onPublished,
}: CostGradeReevaluationModalProps) {
  const isReadOnly = readOnlyBatchId != null;
  const [batch, setBatch] = useState<CostGradeReevaluationBatchOut | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [overwriteManual, setOverwriteManual] = useState(false);
  const [page, setPage] = useState(1);
  const [categoryFilter, setCategoryFilter] = useState<string | undefined>(undefined);
  const [includeUnchanged, setIncludeUnchanged] = useState(false);
  const [reason, setReason] = useState('');
  const [confirmHighRisk, setConfirmHighRisk] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [publishError, setPublishError] = useState<{ status?: number; message: string } | null>(null);
  const [publishedReceipt, setPublishedReceipt] = useState<CostGradeReevaluationBatchOut | null>(null);
  const [confirmOverwriteModal, setConfirmOverwriteModal] = useState(false);
  const reqSeqRef = useRef(0);
  const didInitRef = useRef(false);
  const publishedRef = useRef(false);

  const runPreview = useCallback(
    async (nextOverwrite: boolean) => {
      if (publishedRef.current) return;
      const seq = ++reqSeqRef.current;
      setLoading(true);
      setError(null);
      setPublishError(null);
      setPublishedReceipt(null);
      setPage(1);
      setCategoryFilter(undefined);
      setIncludeUnchanged(false);
      try {
        const res = await costGradeCenterApi.previewReevaluation({
          target_month: targetMonth,
          mode,
          overwrite_manual: nextOverwrite,
          page: 1,
          limit: PAGE_SIZE,
          ...(draftStandards ? { draft_standards: draftStandards } : {}),
          ...(draftDeliveryDepartments ? { draft_delivery_departments: draftDeliveryDepartments } : {}),
          ...(draftMappings ? { draft_mappings: draftMappings } : {}),
        });
        if (seq !== reqSeqRef.current) return;
        setBatch(res);
      } catch (err) {
        if (seq !== reqSeqRef.current) return;
        setBatch(null);
        setError(err instanceof Error ? err.message : '发起改版试算预览失败，请稍后重试');
      } finally {
        if (seq === reqSeqRef.current) setLoading(false);
      }
    },
    [targetMonth, mode, draftStandards, draftDeliveryDepartments, draftMappings],
  );

  const loadBatchPage = useCallback(
    async (batchId: number, nextPage: number, nextCategory?: string, nextIncludeUnchanged = false) => {
      const seq = ++reqSeqRef.current;
      setLoading(true);
      setError(null);
      try {
        const res = await costGradeCenterApi.getReevaluationBatch(batchId, {
          page: nextPage,
          limit: PAGE_SIZE,
          ...(nextCategory ? { change_category: nextCategory } : {}),
          include_unchanged: nextIncludeUnchanged,
        });
        if (seq !== reqSeqRef.current) return;
        setBatch(res);
      } catch (err) {
        if (seq !== reqSeqRef.current) return;
        setError(err instanceof Error ? err.message : '加载试算明细失败，请稍后重试');
      } finally {
        if (seq === reqSeqRef.current) setLoading(false);
      }
    },
    [],
  );

  const runPreviewRef = useRef(runPreview);
  const loadBatchPageRef = useRef(loadBatchPage);
  useEffect(() => {
    runPreviewRef.current = runPreview;
    loadBatchPageRef.current = loadBatchPage;
  }, [runPreview, loadBatchPage]);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (!active || didInitRef.current) return;
      didInitRef.current = true;
      if (readOnlyBatchId != null) {
        void loadBatchPageRef.current(readOnlyBatchId, 1, undefined, false);
      } else {
        void runPreviewRef.current(false);
      }
    });
    return () => {
      active = false;
    };
  }, [readOnlyBatchId]);

  const trimmedReason = reason.trim();
  const reasonValid = trimmedReason.length >= 5 && trimmedReason.length <= 200;
  const canSubmitPublish =
    !isReadOnly &&
    canPublish &&
    Boolean(batch) &&
    batch?.status === 'PREVIEW' &&
    !publishedReceipt &&
    reasonValid &&
    confirmHighRisk &&
    !publishing &&
    !loading;

  async function handlePublish() {
    if (!batch || !canSubmitPublish) return;
    setPublishing(true);
    setPublishError(null);
    try {
      const published = await costGradeCenterApi.publishReevaluation(batch.id, {
        preview_digest: batch.preview_digest,
        reason: trimmedReason,
        confirm_high_risk: true,
      });
      publishedRef.current = true;
      setBatch(published);
      setPublishedReceipt(published);
      setPage(1);
      setCategoryFilter(undefined);
      setIncludeUnchanged(false);
      onPublished?.(published);
    } catch (err) {
      const status = err instanceof ApiError ? err.status : undefined;
      const msg = err instanceof Error ? err.message : '发布批量重评失败，请稍后重试';
      setPublishError({ status, message: msg });
    } finally {
      setPublishing(false);
    }
  }

  const handleToggleOverwrite = (checked: boolean) => {
    if (publishedRef.current) return;
    if (checked) {
      setConfirmOverwriteModal(true);
      return;
    }
    setOverwriteManual(false);
    void runPreview(false);
  };

  const confirmEnableOverwrite = () => {
    setConfirmOverwriteModal(false);
    if (publishedRef.current) return;
    setOverwriteManual(true);
    void runPreview(true);
  };

  const rows = batch?.items ?? [];
  const showSalaryCol = canViewSalary;

  const columns: TableColumnsType<CostGradeReevaluationItemOut> = [
    { title: '工号', dataIndex: 'employee_no', width: 115, fixed: 'left', render: v => v || '—' },
    { title: '姓名', dataIndex: 'person_name', width: 105, fixed: 'left' },
    { title: '当前部门', dataIndex: 'department_name', width: 150, ellipsis: true, render: v => v || '—' },
    { title: '当前岗位', dataIndex: 'position_name', width: 165, ellipsis: true, render: v => v || '—' },
    ...(showSalaryCol
      ? [
          {
            title: '定级薪资基数 (P+A+M)',
            dataIndex: 'salary_basis',
            width: 155,
            align: 'right' as const,
            render: (v: string | null | undefined) => (v != null && v !== '' ? `${formatMoneyDisplay(v)} 元` : '—'),
          },
        ]
      : []),
    {
      title: '变更前标签',
      key: 'before',
      width: 135,
      render: (_, row) => formatLabelWithStatus(row.before_label, row.before_status),
    },
    {
      title: '试算后标签',
      key: 'after',
      width: 135,
      render: (_, row) => (
        <Typography.Text strong>{formatLabelWithStatus(row.after_label, row.after_status)}</Typography.Text>
      ),
    },
    {
      title: '变动类别',
      dataIndex: 'change_category',
      width: 120,
      render: (value: string) => {
        const meta = REEVAL_CHANGE_CATEGORY_META[value] ?? { label: '其他变动', color: 'default' };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    {
      title: '特殊提示',
      key: 'flags',
      width: 200,
      render: (_, row) => {
        const tags = [];
        if (row.special_plan_preserved) tags.push(<Tag key="sp" color="purple">特殊方案保留</Tag>);
        if (row.has_manual_override) tags.push(<Tag key="mo" color="volcano">本月存在人工纠错</Tag>);
        if (showSalaryCol && row.specialist_m_nonzero) tags.push(<Tag key="m" color="gold">专员岗 M≠0</Tag>);
        if (row.location_conflict) tags.push(<Tag key="lc" color="red">地点冲突待核</Tag>);
        return tags.length > 0 ? <Space size={4} wrap>{tags}</Space> : '—';
      },
    },
    {
      title: '说明',
      dataIndex: 'note',
      width: 200,
      ellipsis: true,
      render: v => v || '—',
    },
  ];

  const batchStatusMeta = batch ? (REEVAL_BATCH_STATUS_META[batch.status] ?? { label: '处理中', color: 'default' }) : null;
  const titleText = isReadOnly
    ? `重评批次详情${batch ? ` · ${batch.target_month}` : ''}`
    : `${REEVAL_BATCH_MODE_LABELS[mode] ?? '改版试算预览'} · ${targetMonth}`;

  return (
    <>
      <Drawer
        open={open}
        title={
          <Space wrap>
            <span>{titleText}</span>
            {batchStatusMeta && <Tag color={batchStatusMeta.color}>{batchStatusMeta.label}</Tag>}
          </Space>
        }
        size="large"
        styles={{
          wrapper: { width: 1180, maxWidth: '96vw' },
          body: { paddingBottom: 24 },
        }}
        mask={{ closable: false }}
        closable={!publishing}
        keyboard={!publishing}
        onClose={() => {
          if (!publishing) onClose();
        }}
        footer={
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
            <div>
              {!isReadOnly && batch && !publishedReceipt && (
                <Typography.Text type="secondary">
                  目标生效月：{batch.target_month}（仅影响该月及后续沿用月，绝不倒改历史月份）
                </Typography.Text>
              )}
            </div>
            <Space wrap>
              {!isReadOnly && !publishedReceipt && (
                <Button onClick={() => void runPreview(overwriteManual)} disabled={loading || publishing}>
                  重新试算
                </Button>
              )}
              <Button onClick={onClose} disabled={publishing}>
                {publishedReceipt || isReadOnly ? '关闭' : '取消'}
              </Button>
              {!isReadOnly && !publishedReceipt && canPublish && (
                <Button
                  type="primary"
                  danger
                  loading={publishing}
                  disabled={!canSubmitPublish}
                  onClick={() => void handlePublish()}
                >
                  确认发布并批量重评
                </Button>
              )}
            </Space>
          </div>
        }
      >
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          {!isReadOnly && mode === 'CUTOVER_CALIBRATION' && (
            <Alert
              type="info"
              showIcon
              title="存量校准默认自 2027-01 起生效，不回改 2026-12 历史账"
            />
          )}

          {error && (
            <Alert
              type="error"
              showIcon
              title="试算预览加载失败"
              description={error}
              action={
                !isReadOnly && (
                  <Button size="small" onClick={() => void runPreview(overwriteManual)}>
                    重新试算
                  </Button>
                )
              }
            />
          )}

          {publishedReceipt && (
            <Alert
              type={publishedReceipt.status === 'PARTIAL_FAILED' ? 'warning' : 'success'}
              showIcon
              title={
                publishedReceipt.status === 'PARTIAL_FAILED'
                  ? '规则已生效，部分项目成本重算失败'
                  : '新规则与批量重评已正式发布生效'
              }
              description={
                <Space orientation="vertical" size={4}>
                  <span>
                    生效月份：{publishedReceipt.target_month} · 升档 {publishedReceipt.upgraded_count} 人 · 降档{' '}
                    {publishedReceipt.downgraded_count} 人 · 新增 {publishedReceipt.added_count} 人 · 取消{' '}
                    {publishedReceipt.cancelled_count} 人 · 特殊方案保留 {publishedReceipt.special_preserved_count} 人
                  </span>
                  <span>
                    下游项目异步重算状态：
                    {(publishedReceipt.recalculation_statuses ?? []).length > 0
                      ? (publishedReceipt.recalculation_statuses ?? [])
                          .map(item => RECALC_STATUS_META[item.status]?.label ?? '处理中')
                          .join('、')
                      : '已入队（若无需重算则即时完成）'}
                  </span>
                </Space>
              }
            />
          )}

          {publishError && (
            <Alert
              type="error"
              showIcon
              title={publishError.status === 409 ? '规则基线已变动或存在并发重评冲突' : '发布批量重评失败'}
              description={publishError.message}
              action={
                publishError.status === 409 && !isReadOnly ? (
                  <Button type="primary" size="small" onClick={() => void runPreview(overwriteManual)}>
                    重新试算
                  </Button>
                ) : undefined
              }
            />
          )}

          {loading && !batch ? (
            <div style={{ textAlign: 'center', padding: '48px 0' }}>
              <Spin description="正在执行规则影响试算，请稍候…" />
            </div>
          ) : batch ? (
            <>
              <Row gutter={[12, 12]}>
                <Col xs={12} sm={8} md={4}>
                  <Card size="small">
                    <Statistic title="总评估人数" value={batch.total_evaluated} suffix="人" />
                  </Card>
                </Col>
                <Col xs={12} sm={8} md={4}>
                  <Card size="small">
                    <Statistic title="升档人数" value={batch.upgraded_count} suffix="人" styles={{ content: { color: '#389e0d' } }} />
                  </Card>
                </Col>
                <Col xs={12} sm={8} md={4}>
                  <Card size="small">
                    <Statistic title="降档人数" value={batch.downgraded_count} suffix="人" styles={{ content: { color: '#d46b08' } }} />
                  </Card>
                </Col>
                <Col xs={12} sm={8} md={4}>
                  <Card size="small">
                    <Statistic title="新增标签人数" value={batch.added_count} suffix="人" styles={{ content: { color: '#1677ff' } }} />
                  </Card>
                </Col>
                <Col xs={12} sm={8} md={4}>
                  <Card size="small">
                    <Statistic title="取消标签人数" value={batch.cancelled_count} suffix="人" styles={{ content: { color: '#cf1322' } }} />
                  </Card>
                </Col>
                <Col xs={12} sm={8} md={4}>
                  <Card size="small">
                    <Statistic title="特殊方案保留" value={batch.special_preserved_count} suffix="人" styles={{ content: { color: '#722ed1' } }} />
                  </Card>
                </Col>
              </Row>

              {batch.pending_salary_count > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  title={`另有 ${batch.pending_salary_count} 名交付人员缺少有效薪资档案，将维持「待补标签」状态（不会静默写入 L0）`}
                />
              )}

              <Space wrap style={{ width: '100%', justifyContent: 'space-between' }}>
                <Space wrap>
                  <Select
                    allowClear
                    style={{ width: 170 }}
                    placeholder="按变动类别筛选"
                    aria-label="按变动类别筛选"
                    value={categoryFilter}
                    onChange={val => {
                      setCategoryFilter(val);
                      setPage(1);
                      void loadBatchPage(batch.id, 1, val, includeUnchanged);
                    }}
                    options={Object.entries(REEVAL_CHANGE_CATEGORY_META)
                      .filter(([key]) => includeUnchanged || key !== 'UNCHANGED')
                      .map(([value, meta]) => ({ value, label: meta.label }))}
                  />
                  <Checkbox
                    checked={includeUnchanged}
                    onChange={e => {
                      const next = e.target.checked;
                      const nextCategory = !next && categoryFilter === 'UNCHANGED' ? undefined : categoryFilter;
                      setIncludeUnchanged(next);
                      setCategoryFilter(nextCategory);
                      setPage(1);
                      void loadBatchPage(batch.id, 1, nextCategory, next);
                    }}
                  >
                    显示无变化人员（{batch.unchanged_count} 人）
                  </Checkbox>
                </Space>

                {!isReadOnly && !publishedReceipt && (
                  <Space>
                    <Typography.Text>覆盖本月人工纠错：</Typography.Text>
                    <Switch
                      aria-label="覆盖本月人工纠错"
                      checked={overwriteManual}
                      disabled={loading || publishing}
                      onChange={handleToggleOverwrite}
                    />
                  </Space>
                )}
              </Space>

              <Table<CostGradeReevaluationItemOut>
                rowKey="id"
                bordered
                size="small"
                loading={loading}
                dataSource={rows}
                scroll={{ x: showSalaryCol ? 1560 : 1400 }}
                locale={{ emptyText: '当前筛选条件下无变动人员' }}
                columns={columns}
                pagination={{
                  current: page,
                  pageSize: PAGE_SIZE,
                  total: batch.items_total ?? rows.length,
                  showSizeChanger: false,
                  showTotal: total => `共 ${total} 条明细`,
                  onChange: nextPage => {
                    setPage(nextPage);
                    void loadBatchPage(batch.id, nextPage, categoryFilter, includeUnchanged);
                  },
                }}
              />

              {isReadOnly && batch.reason && (
                <Alert
                  type="info"
                  showIcon
                  title={`发布原因（${batch.published_by_name || batch.previewed_by_name || '系统'}）`}
                  description={batch.reason}
                />
              )}

              {!isReadOnly && !publishedReceipt && (
                <Card size="small" title="高风险发布二次确认">
                  {!canPublish ? (
                    <Alert
                      type="warning"
                      showIcon
                      title="当前账号仅可查看试算预览，无「发布改版并触发全员批量重评」高风险权限，请联系管理员授权或交由授权人发布。"
                    />
                  ) : (
                    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
                      <div>
                        <Typography.Text strong>本次改版/校准原因（必填，5～200 字）：</Typography.Text>
                        <Input.TextArea
                          aria-label="本次改版原因"
                          style={{ marginTop: 6 }}
                          rows={3}
                          maxLength={200}
                          showCount
                          disabled={publishing}
                          placeholder="请填写本次规则改版或上线存量校准依据（例如：2027年1月新成本等级划分上线存量校准，清理职能与PMO误挂标签）"
                          value={reason}
                          onChange={e => setReason(e.target.value)}
                        />
                        {reason.length > 0 && !reasonValid && (
                          <Typography.Text type="danger" style={{ fontSize: 12 }}>
                            变更原因须为 5～200 个字符
                          </Typography.Text>
                        )}
                      </div>
                      <Checkbox
                        checked={confirmHighRisk}
                        disabled={publishing}
                        onChange={e => setConfirmHighRisk(e.target.checked)}
                      >
                        我已核对以上受影响人数与逐人变动明细，确认发布生效并触发全员批量重评（高风险操作）
                      </Checkbox>
                    </Space>
                  )}
                </Card>
              )}
            </>
          ) : null}
        </Space>
      </Drawer>

      <Modal
        open={confirmOverwriteModal}
        title="确认覆盖本月人工纠错"
        okText="确认覆盖并重新试算"
        cancelText="保持不覆盖"
        okButtonProps={{ danger: true }}
        mask={{ closable: false }}
        onOk={confirmEnableOverwrite}
        onCancel={() => setConfirmOverwriteModal(false)}
      >
        <Alert
          type="warning"
          showIcon
          title="默认情况下，目标生效月已存在的人工纠错标签会被保留不被覆写。"
          description="开启「覆盖本月人工纠错」后，将按新规则重新评估并覆盖这些人员在本月的人工纠错值。确认后系统将立即重新执行试算预览。"
        />
      </Modal>
    </>
  );
}
