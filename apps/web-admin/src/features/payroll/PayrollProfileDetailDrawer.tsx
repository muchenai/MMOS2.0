import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ClampedCellText, DateRangePicker } from '@mmos/ui';
import {
  Alert,
  Button,
  DatePicker,
  Descriptions,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Segmented,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import dayjs from 'dayjs';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ApiError } from '../projects/api';
import { CostGradeTimelineDrawer, CostGradeTimelineTable } from '../hr/CostGradeTimelineDrawer';
import {
  COST_GRADE_LABELS_ORDER,
  costGradeCenterApi,
  type CostGradeTimelineItemOut,
} from '../position-costs/costGradeCenterApi';
import {
  payrollApi,
  type PayrollEntityOptionRow,
  type PayrollProfileDetailOut,
  type PayrollSensitiveAuditLogPageOut,
  type PayrollSensitiveRevealOut,
} from './api';
import { PayrollCardSwitchModal } from './PayrollCardSwitchModal';
import {
  CARD_ENTRYPOINT_LABELS,
  CHANGE_TYPE_LABELS,
  COST_SOURCE_LABELS,
  SALARY_LINE_LABELS,
  SENSITIVE_AUDIT_ACTION_LABELS,
  SPECIAL_PLAN_STATUS_META,
  TAX_TYPE_LABELS,
  VERSION_STATUS_META,
  formatPamSummary,
  validatePersonIdNumber,
} from './presentation';

interface PayrollProfileDetailDrawerProps {
  personId: number | null;
  entities: PayrollEntityOptionRow[];
  onClose: () => void;
  onChanged: () => void;
}

export function PayrollProfileDetailDrawer({
  personId,
  entities,
  onClose,
  onChanged,
}: PayrollProfileDetailDrawerProps) {
  const [rawDetail, setDetail] = useState<PayrollProfileDetailOut | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [asOf, setAsOf] = useState<string | undefined>(undefined);
  const [activeTab, setActiveTab] = useState('versions');
  const detail = personId !== null && rawDetail?.person_id === personId ? rawDetail : null;

  // Version modal
  const [versionModalOpen, setVersionModalOpen] = useState(false);
  const [versionForm] = Form.useForm();
  const versionIsProbation = Form.useWatch('is_probation', versionForm);
  const [versionSubmitting, setVersionSubmitting] = useState(false);
  const editedFields = useRef(new Set<string>());

  // Conflict modal
  const [conflictDate, setConflictDate] = useState<string | null>(null);
  const [orderedVersionIds, setOrderedVersionIds] = useState<number[]>([]);
  const [conflictReason, setConflictReason] = useState('');
  const [conflictSubmitting, setConflictSubmitting] = useState(false);

  // Line segment modal
  const [segmentModalOpen, setSegmentModalOpen] = useState(false);
  const [segmentForm] = Form.useForm();
  const [segmentSubmitting, setSegmentSubmitting] = useState(false);

  // Card switch modal
  const [cardModalOpen, setCardModalOpen] = useState(false);

  // Identity modal
  const [identityModalOpen, setIdentityModalOpen] = useState(false);
  const [identityForm] = Form.useForm();
  const [identitySubmitting, setIdentitySubmitting] = useState(false);

  // Special cost plan modal
  const [specialModalOpen, setSpecialModalOpen] = useState(false);
  const [specialForm] = Form.useForm();
  const [specialLabelMode, setSpecialLabelMode] = useState<'standard' | 'custom'>('standard');
  const [specialSubmitting, setSpecialSubmitting] = useState(false);

  // Special cost plan deactivate modal
  const [deactivateTarget, setDeactivateTarget] = useState<{ id: number; version: number; plan_name: string } | null>(null);
  const [deactivateReason, setDeactivateReason] = useState('');
  const [deactivateSubmitting, setDeactivateSubmitting] = useState(false);
  const [deactivateError, setDeactivateError] = useState<{ status?: number; message: string } | null>(null);

  // Cost grade timeline drawer & embedded timeline rows
  const [timelineOpen, setTimelineOpen] = useState(false);
  const [timelineRowsState, setTimelineRowsState] = useState<{
    personId: number;
    items: CostGradeTimelineItemOut[];
  } | null>(null);
  const [timelineLoading, setTimelineLoading] = useState(false);

  // Retention subsidy modal
  const [retentionModalOpen, setRetentionModalOpen] = useState(false);
  const [retentionForm] = Form.useForm();
  const [retentionSubmitting, setRetentionSubmitting] = useState(false);
  const [retentionError, setRetentionError] = useState<string | null>(null);

  // Plaintext reveal modal
  const [revealModalOpen, setRevealModalOpen] = useState(false);
  const [revealReason, setRevealReason] = useState('');
  const [revealSubmitting, setRevealSubmitting] = useState(false);
  const [revealedState, setRevealedState] = useState<{
    personId: number;
    data: PayrollSensitiveRevealOut;
  } | null>(null);
  const revealed =
    personId !== null && revealedState?.personId === personId ? revealedState.data : null;

  // Sensitive audit logs
  const [auditLogsState, setAuditLogsState] = useState<{
    personId: number;
    items: PayrollSensitiveAuditLogPageOut['items'];
  } | null>(null);
  const auditLogs =
    personId !== null && auditLogsState?.personId === personId ? auditLogsState.items : [];
  const [auditLoading, setAuditLoading] = useState(false);

  const activePersonIdRef = useRef<number | null>(null);
  const revealReqSeqRef = useRef(0);

  const loadDetail = useCallback(async (pid: number, queryAsOf?: string, signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const data = await payrollApi.profileDetail(pid, queryAsOf, signal);
      if (signal?.aborted || activePersonIdRef.current !== pid) return;
      setDetail(data);
    } catch (err) {
      if (signal?.aborted || activePersonIdRef.current !== pid) return;
      revealReqSeqRef.current += 1;
      setDetail(null);
      setRevealedState(null);
      setRevealModalOpen(false);
      setRevealReason('');
      setAuditLogsState(null);
      setError(err instanceof Error ? err.message : '加载个人薪资档案失败');
    } finally {
      if (!signal?.aborted && activePersonIdRef.current === pid) setLoading(false);
    }
  }, []);

  const loadAuditLogs = useCallback(async (pid: number, signal?: AbortSignal) => {
    setAuditLoading(true);
    try {
      const res = await payrollApi.sensitiveAuditLogs({ person_id: pid, offset: 0, limit: 30 }, signal);
      if (signal?.aborted || activePersonIdRef.current !== pid) return;
      setAuditLogsState({ personId: pid, items: res.items });
    } catch {
      if (!signal?.aborted && activePersonIdRef.current === pid) {
        setAuditLogsState({ personId: pid, items: [] });
      }
    } finally {
      if (!signal?.aborted && activePersonIdRef.current === pid) setAuditLoading(false);
    }
  }, []);

  const loadCostGradeTimeline = useCallback(async (pid: number, signal?: AbortSignal) => {
    setTimelineLoading(true);
    try {
      const res = await costGradeCenterApi.personTimeline(pid, 1, 20, signal);
      if (signal?.aborted || activePersonIdRef.current !== pid) return;
      setTimelineRowsState({ personId: pid, items: res.items });
    } catch {
      if (!signal?.aborted && activePersonIdRef.current === pid) {
        setTimelineRowsState(null);
      }
    } finally {
      if (!signal?.aborted && activePersonIdRef.current === pid) setTimelineLoading(false);
    }
  }, []);

  useEffect(() => {
    activePersonIdRef.current = personId;
    revealReqSeqRef.current += 1;
    if (personId === null) return;
    const controller = new AbortController();
    Promise.resolve().then(() => {
      if (controller.signal.aborted) return;
      setRevealedState(null);
      setRevealSubmitting(false);
      setRetentionModalOpen(false);
      setRetentionError(null);
      loadDetail(personId, asOf, controller.signal);
      loadAuditLogs(personId, controller.signal);
      loadCostGradeTimeline(personId, controller.signal);
    });
    return () => controller.abort();
  }, [personId, asOf, loadDetail, loadAuditLogs, loadCostGradeTimeline]);

  const conflictCandidates = useMemo(() => {
    if (!detail || !conflictDate) return [];
    return detail.versions.filter(
      v => v.status === 'CONFLICT_PENDING' && v.conflict_group_date === conflictDate,
    );
  }, [detail, conflictDate]);

  const entitySelectOptions = useMemo(() => {
    const base = entities.map(e => ({ value: e.id, label: e.name }));
    const extras: Array<{ id: number; name: string; enabled: boolean }> = [];
    if (detail) {
      extras.push({
        id: detail.payroll_entity_id,
        name: detail.payroll_entity_name,
        enabled: detail.payroll_entity_enabled,
      });
      if (detail.as_of_version) {
        extras.push({
          id: detail.as_of_version.payroll_entity_id,
          name: detail.as_of_version.payroll_entity_name,
          enabled: detail.as_of_version.payroll_entity_enabled,
        });
      }
    }
    for (const item of extras) {
      if (!base.some(opt => opt.value === item.id)) {
        base.unshift({
          value: item.id,
          label: `${item.name}${item.enabled ? '' : '（已停用）'}`,
        });
      }
    }
    return base;
  }, [entities, detail]);

  function fillVersionDefaults(day: string) {
    if (!detail) return;
    const covers = (row: { effective_from: string; effective_to?: string | null }) =>
      row.effective_from <= day && (!row.effective_to || row.effective_to >= day);
    const current = detail.versions.find(row => row.status === 'EFFECTIVE' && covers(row));
    const line = detail.line_segments?.find(covers);
    const defaults = {
      payroll_entity_id: current?.payroll_entity_id,
      tax_type: current?.tax_type,
      salary_line: line?.salary_line ?? current?.salary_line,
      p_amount: current ? Number(current.p_amount) : undefined,
      p_unit: current?.p_unit,
      a_amount: current ? Number(current.a_amount) : undefined,
      a_unit: current?.a_unit,
      m_amount: current ? Number(current.m_amount) : undefined,
      m_unit: current?.m_unit,
      is_probation: current?.is_probation ?? false,
      probation_ratio: Number(current?.probation_ratio ?? '0.8'),
      probation_months: current?.probation_months ?? undefined,
      probation_end_date: current?.probation_end_date ? dayjs(current.probation_end_date) : null,
      position_grade: current?.position_grade ?? '',
      default_performance_plan: current?.default_performance_plan ?? '',
      pm_guaranteed_performance: current?.pm_guaranteed_performance != null ? Number(current.pm_guaranteed_performance) : undefined,
      pm_guaranteed_until: current?.pm_guaranteed_until ? dayjs(current.pm_guaranteed_until) : null,
    };
    // 切换生效日只更新默认值，保留本次手动修改的字段。
    versionForm.setFieldsValue(Object.fromEntries(
      Object.entries(defaults).filter(([key]) => !editedFields.current.has(key)),
    ));
  }

  function openVersionModal() {
    if (!detail) return;
    const today = dayjs();
    editedFields.current.clear();
    versionForm.setFieldsValue({
      effective_from: today,
      change_type: 'PROMOTION',
      intern_probation_offset_days: 0,
      approval_ref: '',
      reason: '',
    });
    fillVersionDefaults(today.format('YYYY-MM-DD'));
    setVersionModalOpen(true);
  }

  async function handleCreateVersion() {
    if (!detail) return;
    try {
      const v = await versionForm.validateFields();
      setVersionSubmitting(true);
      const updated = await payrollApi.createProfileVersion(detail.person_id, {
        effective_from: v.effective_from.format('YYYY-MM-DD'),
        change_type: v.change_type,
        expected_version: detail.version,
        // 未手动指定时让后端继承原主体生效日，调薪不能自动覆盖新签合同。
        ...(editedFields.current.has('payroll_entity_id') ? { payroll_entity_id: v.payroll_entity_id } : {}),
        tax_type: v.tax_type,
        salary_line: v.salary_line,
        p_amount: Number(v.p_amount ?? 0).toFixed(2),
        p_unit: v.p_unit,
        a_amount: Number(v.a_amount ?? 0).toFixed(2),
        a_unit: v.a_unit,
        m_amount: Number(v.m_amount ?? 0).toFixed(2),
        m_unit: v.m_unit,
        is_probation: Boolean(v.is_probation),
        probation_ratio: v.is_probation ? Number(v.probation_ratio ?? 0.8).toFixed(4) : '0.8000',
        probation_months: v.is_probation && v.probation_months != null ? Number(v.probation_months) : null,
        probation_end_date: v.is_probation && v.probation_end_date ? v.probation_end_date.format('YYYY-MM-DD') : null,
        intern_probation_offset_days: v.is_probation ? Number(v.intern_probation_offset_days ?? 0) : 0,
        position_grade: (v.position_grade ?? '').trim(),
        default_performance_plan: (v.default_performance_plan ?? '').trim(),
        pm_guaranteed_performance: v.pm_guaranteed_performance != null ? Number(v.pm_guaranteed_performance).toFixed(2) : null,
        pm_guaranteed_until: v.pm_guaranteed_until ? v.pm_guaranteed_until.format('YYYY-MM-DD') : null,
        approval_ref: (v.approval_ref ?? '').trim(),
        reason: (v.reason ?? '').trim(),
      });
      setDetail(updated);
      setVersionModalOpen(false);
      if (updated.conflict_dates.length > 0) {
        message.warning('检测到同日多条薪资变动，系统已暂停自动覆盖并标记为「同日冲突待核」，请人工确认排序');
      } else {
        message.success('薪资版本已保存');
        if (updated.cost_grade?.specialist_m_nonzero) {
          message.warning('专员岗位管理补贴 M 非 0，已按 P+A+M 定级并纳入复核提示');
        }
      }
      onChanged();
      loadAuditLogs(detail.person_id);
      loadCostGradeTimeline(detail.person_id);
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      message.error(err instanceof Error ? err.message : '录入薪资版本失败');
    } finally {
      setVersionSubmitting(false);
    }
  }

  function openConflictModal(targetDate: string) {
    if (!detail) return;
    const rows = detail.versions
      .filter(v => v.status === 'CONFLICT_PENDING' && v.conflict_group_date === targetDate)
      .sort((a, b) => a.version_no - b.version_no);
    setConflictDate(targetDate);
    setOrderedVersionIds(rows.map(r => r.id));
    setConflictReason('');
  }

  function moveConflictItem(index: number, delta: -1 | 1) {
    const next = [...orderedVersionIds];
    const swap = index + delta;
    if (swap < 0 || swap >= next.length) return;
    [next[index], next[swap]] = [next[swap], next[index]];
    setOrderedVersionIds(next);
  }

  async function handleResolveConflict() {
    if (!detail || !conflictDate) return;
    if (!conflictReason.trim()) {
      message.error('请填写同日冲突核对说明');
      return;
    }
    setConflictSubmitting(true);
    try {
      const updated = await payrollApi.resolveConflict(detail.person_id, {
        conflict_date: conflictDate,
        ordered_version_ids: orderedVersionIds,
        reason: conflictReason.trim(),
        expected_version: detail.version,
      });
      setDetail(updated);
      setConflictDate(null);
      message.success('同日冲突已按人工排序确认生效');
      if (updated.cost_grade?.specialist_m_nonzero) {
        message.warning('专员岗位管理补贴 M 非 0，已按 P+A+M 定级并纳入复核提示');
      }
      onChanged();
      loadAuditLogs(detail.person_id);
      loadCostGradeTimeline(detail.person_id);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '确认同日冲突排序失败');
    } finally {
      setConflictSubmitting(false);
    }
  }

  async function handleAddSegment() {
    if (!detail) return;
    try {
      const v = await segmentForm.validateFields();
      setSegmentSubmitting(true);
      const updated = await payrollApi.addLineSegment(detail.person_id, {
        salary_line: v.salary_line,
        effective_from: v.effective_from.format('YYYY-MM-DD'),
        reason: (v.reason ?? '').trim(),
        expected_version: detail.version,
      });
      setDetail(updated);
      setSegmentModalOpen(false);
      message.success('薪资线路分段已添加');
      onChanged();
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      message.error(err instanceof Error ? err.message : '添加线路分段失败');
    } finally {
      setSegmentSubmitting(false);
    }
  }

  async function handleSaveIdentity() {
    if (!detail) return;
    try {
      const v = await identityForm.validateFields();
      setIdentitySubmitting(true);
      await payrollApi.updateIdentity(detail.person_id, {
        id_number: v.id_number.trim(),
        reason: (v.reason ?? '').trim(),
      });
      message.success('员工身份证号已加密落库并脱敏展示');
      setIdentityModalOpen(false);
      setRevealedState(null);
      loadDetail(detail.person_id, asOf);
      onChanged();
      loadAuditLogs(detail.person_id);
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      message.error(err instanceof Error ? err.message : '保存证件号失败');
    } finally {
      setIdentitySubmitting(false);
    }
  }

  async function handleCreateSpecialPlan() {
    if (!detail) return;
    try {
      const v = await specialForm.validateFields();
      setSpecialSubmitting(true);
      await payrollApi.createSpecialCostPlan(detail.person_id, {
        plan_name: v.plan_name.trim(),
        label: v.label.trim(),
        effective_from: v.date_range[0].format('YYYY-MM-DD'),
        effective_to: v.date_range[1].format('YYYY-MM-DD'),
        daily_rate: v.daily_rate != null ? Number(v.daily_rate).toFixed(2) : null,
        note: (v.note ?? '').trim(),
      });
      message.success('特殊成本方案已保存，有效期内优先于常规自动定级');
      setSpecialModalOpen(false);
      loadDetail(detail.person_id, asOf);
      loadCostGradeTimeline(detail.person_id);
      onChanged();
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      message.error(err instanceof Error ? err.message : '保存特殊成本方案失败');
    } finally {
      setSpecialSubmitting(false);
    }
  }

  async function handleDeactivateSpecialPlan() {
    if (!detail || !deactivateTarget) return;
    const cleanReason = deactivateReason.trim();
    if (!cleanReason) {
      setDeactivateError({ message: '请填写停用原因' });
      return;
    }
    setDeactivateSubmitting(true);
    setDeactivateError(null);
    try {
      await payrollApi.deactivateSpecialCostPlan(detail.person_id, deactivateTarget.id, {
        reason: cleanReason,
        expected_version: deactivateTarget.version,
      });
      message.success('特殊成本方案已停用并按当前部门自动回退或取消标签');
      setDeactivateTarget(null);
      setDeactivateReason('');
      loadDetail(detail.person_id, asOf);
      loadCostGradeTimeline(detail.person_id);
      onChanged();
    } catch (err) {
      const status = err instanceof ApiError ? err.status : undefined;
      setDeactivateError({
        status,
        message: err instanceof Error ? err.message : '停用特殊成本方案失败',
      });
    } finally {
      setDeactivateSubmitting(false);
    }
  }

  async function handleRevealPlaintext() {
    if (!detail) return;
    if (!revealReason.trim()) {
      message.error('查看明文必须填写查看原因');
      return;
    }
    const targetPersonId = detail.person_id;
    const reqSeq = ++revealReqSeqRef.current;
    setRevealSubmitting(true);
    try {
      const res = await payrollApi.revealSensitive(targetPersonId, {
        fields: ['bank_card', 'id_number'],
        reason: revealReason.trim(),
      });
      if (activePersonIdRef.current !== targetPersonId || revealReqSeqRef.current !== reqSeq) {
        return;
      }
      setRevealedState({ personId: targetPersonId, data: res });
      setRevealModalOpen(false);
      setRevealReason('');
      message.success(`敏感明文已受控展示（审计单号 #${res.audit_log_id}）`);
      loadAuditLogs(targetPersonId);
    } catch (err) {
      if (activePersonIdRef.current !== targetPersonId || revealReqSeqRef.current !== reqSeq) {
        return;
      }
      message.error(err instanceof Error ? err.message : '查看明文失败');
    } finally {
      if (revealReqSeqRef.current === reqSeq) {
        setRevealSubmitting(false);
      }
    }
  }

  return (
    <>
      <Drawer
        open={personId !== null}
        title={detail ? `个人薪资档案 · ${detail.person_name}（${detail.employee_no || '无工号'}）` : '个人薪资档案详情'}
        size="large"
        styles={{ wrapper: { width: 960, maxWidth: '95vw' } }}
        onClose={() => {
          activePersonIdRef.current = null;
          revealReqSeqRef.current += 1;
          setAsOf(undefined);
          setRevealedState(null);
          setRevealSubmitting(false);
          onClose();
        }}
        extra={
          detail && (
            <Space>
              {detail.can_manage && (
                <Button type="primary" onClick={openVersionModal}>
                  新增薪资变动
                </Button>
              )}
              <Button
                onClick={() => {
                  setRevealedState(null);
                  loadDetail(detail.person_id, asOf);
                  loadCostGradeTimeline(detail.person_id);
                }}
                loading={loading}
              >
                刷新
              </Button>
            </Space>
          )
        }
      >
        {error && <Alert type="error" showIcon style={{ marginBottom: 16 }} title={error} />}
        {detail && (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            {detail.conflict_dates.length > 0 && (
              <Alert
                type="error"
                showIcon
                title={`存在同日冲突待核版本（${detail.conflict_dates.join('、')}）`}
                description="同一生效日期出现多条薪资变动，系统已暂停自动覆盖，请人工确认先后排序后生效。"
                action={
                  detail.can_manage && (
                    <Button danger size="small" onClick={() => openConflictModal(detail.conflict_dates[0])}>
                      人工排序确认
                    </Button>
                  )
                }
              />
            )}

            <Descriptions bordered size="small" column={{ xs: 1, sm: 3 }}>
              <Descriptions.Item label="发薪/报税主体">
                <Space size={4}>
                  <span>{detail.payroll_entity_name}</span>
                  {!detail.payroll_entity_enabled && <Tag>历史主体已停用</Tag>}
                </Space>
              </Descriptions.Item>
              <Descriptions.Item label="薪资线路">
                <Tag color={detail.salary_line === 'PROJECT' ? 'blue' : 'geekblue'}>
                  {SALARY_LINE_LABELS[detail.salary_line] ?? detail.salary_line}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="报税类型">
                {TAX_TYPE_LABELS[detail.tax_type] ?? detail.tax_type}
              </Descriptions.Item>
              <Descriptions.Item label="岗位职级 / 绩效方案">
                {[detail.position_grade || '未设职级', detail.default_performance_plan || '默认方案'].join(' · ')}
              </Descriptions.Item>
              <Descriptions.Item label="试用期与预计转正">
                {detail.is_probation
                  ? `试用中（折算 ${(Number(detail.probation_ratio) * 100).toFixed(0)}%，预计转正 ${detail.probation_end_date ?? '未设'}）`
                  : '已过试用期 / 非试用'}
              </Descriptions.Item>
              <Descriptions.Item label="稳岗补贴">
                <Space size={6} wrap>
                  {detail.retention_subsidy_active
                    ? <Tag color="green">生效中（{detail.retention_subsidy_amount} 元/月）</Tag>
                    : <Typography.Text type="secondary">未生效</Typography.Text>}
                  {detail.can_manage && (
                    <Button
                      type="link"
                      size="small"
                      style={{ paddingInline: 0 }}
                      onClick={() => {
                        setRetentionError(null);
                        retentionForm.setFieldsValue({
                          active: detail.retention_subsidy_active,
                          amount: Number(detail.retention_subsidy_amount || '500'),
                          effective_month: detail.retention_subsidy_effective_month
                            ? dayjs(detail.retention_subsidy_effective_month)
                            : null,
                          cancelled_month: detail.retention_subsidy_cancelled_month
                            ? dayjs(detail.retention_subsidy_cancelled_month)
                            : null,
                          note: '',
                        });
                        setRetentionModalOpen(true);
                      }}
                    >
                      编辑
                    </Button>
                  )}
                </Space>
              </Descriptions.Item>
              <Descriptions.Item label="生效成本标签">
                <Space size={6} wrap>
                  {detail.cost_grade.source_mode === 'SPECIAL_PLAN' && detail.cost_grade.effective_label ? (
                    <>
                      <Tag color="purple">{detail.cost_grade.effective_label}</Tag>
                      <Typography.Text type="secondary">
                        {COST_SOURCE_LABELS.SPECIAL_PLAN}
                      </Typography.Text>
                    </>
                  ) : detail.cost_grade.in_delivery_scope === false ? (
                    <Tag>职能岗位不参与成本分级</Tag>
                  ) : detail.cost_grade.effective_label ? (
                    <>
                      <Tag color="cyan">{detail.cost_grade.effective_label}</Tag>
                      <Typography.Text type="secondary">
                        {COST_SOURCE_LABELS[detail.cost_grade.source_mode] ?? '自动定级'}
                      </Typography.Text>
                    </>
                  ) : detail.cost_grade.source_mode === 'TRANSFER_OUT_FUNCTIONAL' ? (
                    <Tag>已取消（转出至职能）</Tag>
                  ) : (
                    <Tag color="warning">待补标签</Tag>
                  )}
                  {detail.cost_grade.specialist_m_nonzero && (
                    <Tag color="gold">专员岗 M≠0 提示</Tag>
                  )}
                </Space>
              </Descriptions.Item>
              <Descriptions.Item label="PM 保底绩效">
                {detail.pm_guaranteed_performance
                  ? `${detail.pm_guaranteed_performance} 元/月（截至 ${detail.pm_guaranteed_until ?? '不限'}）`
                  : '—'}
              </Descriptions.Item>
              <Descriptions.Item label="唯一当前发薪卡">
                {detail.current_card
                  ? `${detail.current_card.bank_name}（尾号 ${detail.current_card.last4}）`
                  : <Typography.Text type="secondary">待绑定</Typography.Text>}
              </Descriptions.Item>
            </Descriptions>

            <Tabs
              activeKey={activeTab}
              onChange={setActiveTab}
              items={[
                {
                  key: 'versions',
                  label: `生效期版本（${detail.versions.length}）`,
                  children: (
                    <Space orientation="vertical" size={14} style={{ width: '100%' }}>
                      <Space wrap>
                        <Typography.Text>按历史/指定日期反查有效薪资标准：</Typography.Text>
                        <DatePicker
                          value={asOf ? dayjs(asOf) : dayjs(detail.as_of)}
                          onChange={val => setAsOf(val ? val.format('YYYY-MM-DD') : undefined)}
                          allowClear
                        />
                        {detail.as_of_version ? (
                          <Tag color="green">
                            {detail.as_of} 生效版本 v{detail.as_of_version.version_no}：{formatPamSummary(detail.as_of_version)}
                          </Tag>
                        ) : (
                          <Tag>所选日期尚无生效版本</Tag>
                        )}
                      </Space>

                      <Table
                        rowKey="id"
                        bordered
                        size="small"
                        pagination={false}
                        dataSource={detail.versions}
                        scroll={{ x: 860 }}
                        columns={[
                          { title: '版本', dataIndex: 'version_no', width: 64, render: (v: number) => `v${v}` },
                          {
                            title: '生效区间',
                            key: 'range',
                            width: 175,
                            render: (_, row) => `${row.effective_from} ~ ${row.effective_to ?? '至今'}`,
                          },
                          {
                            title: '变动类型',
                            dataIndex: 'change_type',
                            width: 130,
                            render: (v: string) => CHANGE_TYPE_LABELS[v] ?? v,
                          },
                          {
                            title: '状态',
                            dataIndex: 'status',
                            width: 115,
                            render: (v: string) => {
                              const meta = VERSION_STATUS_META[v] ?? { label: '状态待识别', color: 'default' };
                              return <Tag color={meta.color}>{meta.label}</Tag>;
                            },
                          },
                          {
                            title: 'P / A / M 薪资标准',
                            key: 'pam',
                            width: 220,
                            render: (_, row) => formatPamSummary(row),
                          },
                          {
                            title: '发薪主体 / 线路',
                            key: 'entity',
                            width: 140,
                            render: (_, row) => `${row.payroll_entity_name} · ${SALARY_LINE_LABELS[row.salary_line] ?? '未知条线'}`,
                          },
                          {
                            title: '审批单号 / 说明',
                            key: 'reason',
                            width: 180,
                            render: (_, row) => (
                              <ClampedCellText
                                text={[row.approval_ref, row.reason].filter(Boolean).join(' · ')}
                                emptyText="—"
                              />
                            ),
                          },
                        ]}
                      />

                      <div>
                        <Space style={{ marginBottom: 8, width: '100%', justifyContent: 'space-between' }}>
                          <Typography.Text strong>薪资线路生效分段（支持月中跨线）</Typography.Text>
                          {detail.can_manage && (
                            <Button
                              size="small"
                              onClick={() => {
                                segmentForm.setFieldsValue({
                                  salary_line: detail.salary_line === 'PROJECT' ? 'FUNCTIONAL' : 'PROJECT',
                                  effective_from: dayjs(),
                                  reason: '',
                                });
                                setSegmentModalOpen(true);
                              }}
                            >
                              新增线路分段
                            </Button>
                          )}
                        </Space>
                        <Table
                          rowKey="id"
                          bordered
                          size="small"
                          pagination={false}
                          dataSource={detail.line_segments}
                          columns={[
                            {
                              title: '薪资线路',
                              dataIndex: 'salary_line',
                              width: 110,
                              render: (v: string) => SALARY_LINE_LABELS[v] ?? v,
                            },
                            {
                              title: '生效区间',
                              key: 'range',
                              width: 190,
                              render: (_, row) => `${row.effective_from} ~ ${row.effective_to ?? '至今'}`,
                            },
                            { title: '说明', dataIndex: 'reason', render: (v: string) => v || '—' },
                            { title: '操作人', dataIndex: 'created_by_name', width: 100, render: (v: string | null) => v || '系统' },
                          ]}
                        />
                      </div>
                    </Space>
                  ),
                },
                {
                  key: 'card-identity',
                  label: '发薪卡与证件脱敏',
                  children: (
                    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
                      <Space wrap>
                        {detail.can_change_bank_card && (
                          <Button type="primary" onClick={() => setCardModalOpen(true)}>
                            变更发薪卡
                          </Button>
                        )}
                        {detail.can_manage && (
                          <Button
                            onClick={() => {
                              identityForm.resetFields();
                              setIdentityModalOpen(true);
                            }}
                          >
                            {detail.has_id_number ? '更新身份证号（密文）' : '录入身份证号（密文）'}
                          </Button>
                        )}
                        {detail.can_export_sensitive && (
                          <Button onClick={() => setRevealModalOpen(true)}>
                            受控查看明文（记审计）
                          </Button>
                        )}
                      </Space>

                      {revealed && (
                        <Alert
                          type="warning"
                          showIcon
                          title={`已记录敏感明文查看审计（审计单号 #${revealed.audit_log_id}）`}
                          description={
                            <Space orientation="vertical" size={4}>
                              <span>发薪卡明文：{revealed.bank_card_plain ? `${revealed.bank_name ?? ''} ${revealed.bank_card_plain}` : '未登记'}</span>
                              <span>身份证号明文：{revealed.id_number_plain ?? '未登记'}</span>
                            </Space>
                          }
                          closable
                          onClose={() => setRevealedState(null)}
                        />
                      )}

                      <Descriptions bordered size="small" column={2}>
                        <Descriptions.Item label="身份证号（默认脱敏隐藏出生日）">
                          {detail.id_number_masked ?? '未录入'}
                        </Descriptions.Item>
                        <Descriptions.Item label="唯一当前发薪卡">
                          {detail.current_card ? (
                            <Space size={6}>
                              <Tag color="blue">当前发薪卡</Tag>
                              <span>{detail.current_card.bank_name} {detail.current_card.account_number_masked}</span>
                            </Space>
                          ) : '尚未初始化'}
                        </Descriptions.Item>
                      </Descriptions>

                      <Table
                        rowKey="id"
                        bordered
                        size="small"
                        pagination={false}
                        dataSource={detail.card_change_logs}
                        locale={{ emptyText: '暂无发薪卡变更日志' }}
                        columns={[
                          {
                            title: '入口',
                            dataIndex: 'entrypoint',
                            width: 140,
                            render: (v: string) => CARD_ENTRYPOINT_LABELS[v] ?? v,
                          },
                          {
                            title: '变更前发薪卡',
                            key: 'from',
                            render: (_, row) => (row.from_last4 ? `${row.from_bank_name} 尾号${row.from_last4}` : '首次初始化'),
                          },
                          {
                            title: '变更后发薪卡',
                            key: 'to',
                            render: (_, row) => `${row.to_bank_name} 尾号${row.to_last4}`,
                          },
                          { title: '原因 / 审批单号', key: 'reason', render: (_, row) => [row.reason, row.approval_ref].filter(Boolean).join(' · ') },
                          { title: '操作人', dataIndex: 'actor_name', width: 90, render: (v: string | null) => v || '系统' },
                          { title: '生效时间', dataIndex: 'effective_at', width: 150, render: formatDateTime },
                        ]}
                      />
                    </Space>
                  ),
                },
                {
                  key: 'cost-grade',
                  label: '16项成本定级与特殊方案',
                  children: (
                    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
                      <Alert
                        type="info"
                        showIcon
                        title="按公司薪资标准自动定级（左开右闭连续区间 · 试用期不折算）"
                        description={
                          detail.cost_grade.in_delivery_scope === false
                            ? '当前人员归属职能部门，按规则「职能岗位不参与成本分级」；若后续调岗至交付部门，系统将自动计算并生效成本级别。'
                            : `常规标准定级为「${detail.cost_grade.standard_label || '待补标签'}」，绝不随上月实发工资滚动变化；特殊成本方案在有效期内优先对外输出，到期或停用后自动回退最新常规标准（若已转职能则自动取消）。`
                        }
                      />
                      <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
                        <Typography.Text strong>特殊成本方案（如魔鬼训练营第 1/2/3 月阶梯成本）</Typography.Text>
                        <Space>
                          <Button size="small" onClick={() => setTimelineOpen(true)}>
                            查看变更时间轴
                          </Button>
                          {detail.can_manage_special_cost && (
                            <Button
                              type="primary"
                              size="small"
                              onClick={() => {
                                specialForm.resetFields();
                                setSpecialLabelMode('standard');
                                setSpecialModalOpen(true);
                              }}
                            >
                              新增特殊成本方案
                            </Button>
                          )}
                        </Space>
                      </Space>
                      <Table
                        rowKey="id"
                        bordered
                        size="small"
                        pagination={false}
                        dataSource={detail.special_cost_plans}
                        locale={{ emptyText: '暂无特殊成本方案，当前使用常规标准定级' }}
                        columns={[
                          { title: '方案名称', dataIndex: 'plan_name', width: 150 },
                          { title: '输出标签', dataIndex: 'label', width: 140, render: (v: string) => <Tag color="purple">{v}</Tag> },
                          { title: '日成本参考', dataIndex: 'daily_rate', width: 100, render: (v: string | null) => (v ? `${v} 元` : '沿用标准') },
                          { title: '有效期', key: 'range', width: 185, render: (_, row) => `${row.effective_from} ~ ${row.effective_to}` },
                          {
                            title: '状态',
                            dataIndex: 'status',
                            width: 110,
                            render: (v: string) => {
                              const meta = SPECIAL_PLAN_STATUS_META[v] ?? { label: '状态待识别', color: 'default' };
                              return <Tag color={meta.color}>{meta.label}</Tag>;
                            },
                          },
                          {
                            title: '操作',
                            key: 'actions',
                            width: 85,
                            render: (_, row) =>
                              detail.can_manage_special_cost &&
                              row.is_active &&
                              (row.status === 'ACTIVE' || row.status === 'SCHEDULED') ? (
                                <Button
                                  type="link"
                                  size="small"
                                  danger
                                  onClick={() => {
                                    setDeactivateError(null);
                                    setDeactivateReason('');
                                    setDeactivateTarget({
                                      id: row.id,
                                      version: row.version,
                                      plan_name: row.plan_name,
                                    });
                                  }}
                                >
                                  停用
                                </Button>
                              ) : (
                                '—'
                              ),
                          },
                        ]}
                      />

                      <Typography.Text strong>成本定级变更记录</Typography.Text>
                      <CostGradeTimelineTable
                        loading={timelineLoading}
                        items={
                          personId !== null && timelineRowsState?.personId === personId
                            ? timelineRowsState.items
                            : (detail.cost_grade_logs ?? []).map(log => ({
                                id: log.id,
                                effective_month: log.effective_month,
                                before_label: log.before_label,
                                before_status: log.before_label
                                  ? null
                                  : log.source_mode === 'TRANSFER_INTO_DELIVERY'
                                    ? 'EXEMPT'
                                    : 'PENDING',
                                after_label: log.after_label,
                                after_status: log.after_label
                                  ? null
                                  : ['TRANSFER_OUT_FUNCTIONAL', 'RULE_REEVALUATION', 'SPECIAL_PLAN_EXPIRED'].includes(
                                        log.source_mode,
                                      )
                                    ? 'CANCELLED'
                                    : 'PENDING',
                                source_mode: log.source_mode,
                                source_mode_label: COST_SOURCE_LABELS[log.source_mode] ?? '自动更新',
                                trigger_ref: log.trigger_version_id
                                  ? `薪资档案版本 #${log.trigger_version_id}`
                                  : log.special_plan_id
                                    ? `特殊成本方案 #${log.special_plan_id}`
                                    : '',
                                reason: log.reason,
                                actor_name: log.actor_name ?? '',
                                is_system: !log.actor_name,
                                specialist_m_nonzero: false,
                                location_conflict: false,
                                created_at: log.created_at,
                              }))
                        }
                      />
                    </Space>
                  ),
                },
                {
                  key: 'audit',
                  label: '专属敏感审计',
                  children: (
                    <Table
                      rowKey="id"
                      bordered
                      size="small"
                      loading={auditLoading}
                      pagination={false}
                      dataSource={auditLogs}
                      locale={{ emptyText: '暂无专属敏感审计记录' }}
                      columns={[
                        {
                          title: '动作',
                          dataIndex: 'action',
                          width: 150,
                          render: (v: string) => SENSITIVE_AUDIT_ACTION_LABELS[v] ?? v,
                        },
                        { title: '操作人', dataIndex: 'actor_name', width: 100, render: (v: string | null) => v || '系统' },
                        { title: '原因说明', dataIndex: 'reason', render: (v: string) => <ClampedCellText text={v} emptyText="—" /> },
                        {
                          title: '导出校验码',
                          dataIndex: 'export_sha256',
                          width: 150,
                          render: (v: string | null) => (v ? `${v.slice(0, 12)}…` : '—'),
                        },
                        { title: '时间', dataIndex: 'created_at', width: 150, render: formatDateTime },
                      ]}
                    />
                  ),
                },
              ]}
            />
          </Space>
        )}
      </Drawer>

      {/* 新增薪资变动版本弹窗 */}
      <Modal
        open={versionModalOpen}
        title={`新增薪资变动版本 · ${detail?.person_name ?? ''}`}
        okText="保存新版本"
        cancelText="取消"
        width={680}
        confirmLoading={versionSubmitting}
        onOk={handleCreateVersion}
        onCancel={() => setVersionModalOpen(false)}
        destroyOnHidden
      >
        <Form
          form={versionForm}
          layout="vertical"
          onValuesChange={changed => {
            for (const name of Object.keys(changed)) editedFields.current.add(name);
            if (changed.effective_from) fillVersionDefaults(changed.effective_from.format('YYYY-MM-DD'));
          }}
        >
          <Space style={{ width: '100%' }} size={12} align="start" wrap>
            <Form.Item name="effective_from" label="生效日期" rules={[{ required: true, message: '请选择生效日期' }]}>
              <DatePicker />
            </Form.Item>
            <Form.Item name="change_type" label="变动类型" rules={[{ required: true }]}>
              <Select
                style={{ width: 200 }}
                options={['CONVERSION', 'INTERN_LOCATION_CHANGE', 'TRANSFER', 'PROMOTION', 'INTERN_RETENTION', 'MANUAL_ADJUSTMENT'].map(
                  code => ({ value: code, label: CHANGE_TYPE_LABELS[code] }),
                )}
              />
            </Form.Item>
            <Form.Item name="payroll_entity_id" label="发薪主体" rules={[{ required: true }]}>
              <Select
                style={{ width: 180 }}
                options={entitySelectOptions}
                onSelect={() => editedFields.current.add('payroll_entity_id')}
              />
            </Form.Item>
            <Form.Item name="tax_type" label="报税类型" rules={[{ required: true }]}>
              <Select
                style={{ width: 130 }}
                options={[
                  { value: 'WAGES_SALARIES', label: '工资薪金' },
                  { value: 'CONTINUOUS_LABOR', label: '连续劳务' },
                  { value: 'NON_CONTINUOUS_LABOR', label: '非连续劳务' },
                  { value: 'LABOR_REMUNERATION', label: '劳务报酬（未细分）' },
                  { value: 'INTERN_STIPEND', label: '实习劳务' },
                ]}
              />
            </Form.Item>
            <Form.Item name="salary_line" label="薪资线路" rules={[{ required: true }]}>
              <Select
                style={{ width: 120 }}
                options={[
                  { value: 'PROJECT', label: '项目线' },
                  { value: 'FUNCTIONAL', label: '职能线' },
                ]}
              />
            </Form.Item>
          </Space>
          <Space size={12} wrap>
            <Form.Item name="p_amount" label="基础底薪 P" rules={[{ required: true }]}>
              <InputNumber min={0} precision={2} style={{ width: 130 }} />
            </Form.Item>
            <Form.Item name="p_unit" label="底薪单位" rules={[{ required: true }]}>
              <Select style={{ width: 100 }} options={[{ value: 'MONTHLY', label: '月薪' }, { value: 'DAILY', label: '日薪' }]} />
            </Form.Item>
            <Form.Item name="a_amount" label="能力补贴 A" rules={[{ required: true }]}>
              <InputNumber min={0} precision={2} style={{ width: 130 }} />
            </Form.Item>
            <Form.Item name="a_unit" label="能力单位" rules={[{ required: true }]}>
              <Select style={{ width: 100 }} options={[{ value: 'MONTHLY', label: '月薪' }, { value: 'DAILY', label: '日薪' }]} />
            </Form.Item>
          </Space>
          <Space size={12} wrap>
            <Form.Item name="m_amount" label="管理补贴 M" rules={[{ required: true }]}>
              <InputNumber min={0} precision={2} style={{ width: 130 }} />
            </Form.Item>
            <Form.Item name="m_unit" label="管理单位" rules={[{ required: true }]}>
              <Select style={{ width: 100 }} options={[{ value: 'MONTHLY', label: '月薪' }, { value: 'DAILY', label: '日薪' }]} />
            </Form.Item>
            <Form.Item name="is_probation" label="是否试用期" valuePropName="checked">
              <Switch />
            </Form.Item>
            {versionIsProbation && (
              <>
                <Form.Item
                  name="probation_ratio"
                  label="试用折算比例"
                  rules={[{ required: true, message: '请填写试用折算比例' }]}
                >
                  <InputNumber min={0.1} max={1} step={0.05} precision={2} style={{ width: 100 }} />
                </Form.Item>
                <Form.Item
                  name="probation_months"
                  label="试用期月数"
                  rules={[{ required: true, message: '请填写试用期月数' }]}
                >
                  <InputNumber min={1} max={24} precision={0} style={{ width: 95 }} />
                </Form.Item>
                <Form.Item
                  name="probation_end_date"
                  label="预计转正日期"
                  rules={[{ required: true, message: '请选择预计转正日期' }]}
                >
                  <DatePicker />
                </Form.Item>
                <Form.Item name="intern_probation_offset_days" label="实习抵扣试用天数">
                  <InputNumber min={0} max={366} precision={0} style={{ width: 110 }} />
                </Form.Item>
              </>
            )}
          </Space>
          <Space size={12} wrap>
            <Form.Item name="position_grade" label="岗位职级">
              <Input style={{ width: 150 }} placeholder="如 L3 / PM / PA" maxLength={64} />
            </Form.Item>
            <Form.Item name="default_performance_plan" label="默认绩效方案">
              <Input style={{ width: 160 }} placeholder="如 交付绩效A / PM绩效" maxLength={128} />
            </Form.Item>
            <Form.Item name="pm_guaranteed_performance" label="PM 保底绩效">
              <InputNumber min={0} precision={2} style={{ width: 120 }} />
            </Form.Item>
            <Form.Item name="pm_guaranteed_until" label="保底截止日">
              <DatePicker />
            </Form.Item>
            <Form.Item name="approval_ref" label="关联飞书审批单号">
              <Input style={{ width: 180 }} placeholder="选填" maxLength={128} />
            </Form.Item>
          </Space>
          <Form.Item
            name="reason"
            label="变动说明"
            dependencies={['approval_ref']}
            rules={[({ getFieldValue }) => ({
              validator: (_, value?: string) =>
                value?.trim() || getFieldValue('approval_ref')?.trim()
                  ? Promise.resolve()
                  : Promise.reject(new Error('请填写关联审批单号或变动说明')),
            })]}
          >
            <Input.TextArea rows={2} maxLength={500} placeholder="说明本次调薪/转正/晋升/调岗/实习留任依据" />
          </Form.Item>
        </Form>
      </Modal>

      {/* 同日冲突人工排序确认弹窗 */}
      <Modal
        open={Boolean(conflictDate)}
        title={`同日冲突人工排序确认（${conflictDate ?? ''}）`}
        okText="确认排序并生效"
        cancelText="取消"
        confirmLoading={conflictSubmitting}
        onOk={handleResolveConflict}
        onCancel={() => setConflictDate(null)}
        destroyOnHidden
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          title="请按业务发生先后顺序排列当日版本；排在最末位的版本将作为当日最终生效薪资标准，其余版本保留为「已替代」历史记录。"
        />
        <Space orientation="vertical" size={8} style={{ width: '100%', marginBottom: 12 }}>
          {orderedVersionIds.map((vid, idx) => {
            const ver = conflictCandidates.find(c => c.id === vid);
            if (!ver) return null;
            return (
              <div
                key={vid}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '8px 12px',
                  border: '1px solid #d9e2ec',
                  borderRadius: 8,
                  background: idx === orderedVersionIds.length - 1 ? '#f0f7ff' : '#fafbfc',
                }}
              >
                <div>
                  <Tag color={idx === orderedVersionIds.length - 1 ? 'green' : 'default'}>
                    第 {idx + 1} 顺位{idx === orderedVersionIds.length - 1 ? '（最终生效）' : ''}
                  </Tag>
                  <Typography.Text strong>v{ver.version_no} {CHANGE_TYPE_LABELS[ver.change_type] ?? ver.change_type}</Typography.Text>
                  <div style={{ fontSize: 12, color: '#64748b' }}>
                    {formatPamSummary(ver)} {ver.approval_ref ? `· ${ver.approval_ref}` : ''}
                  </div>
                </div>
                <Space size={4}>
                  <Button size="small" disabled={idx === 0} onClick={() => moveConflictItem(idx, -1)}>上移</Button>
                  <Button size="small" disabled={idx === orderedVersionIds.length - 1} onClick={() => moveConflictItem(idx, 1)}>下移</Button>
                </Space>
              </div>
            );
          })}
        </Space>
        <Input.TextArea
          rows={2}
          placeholder="必填：核对说明（例如：按飞书审批通过时间确认先转正后晋升）"
          value={conflictReason}
          onChange={e => setConflictReason(e.target.value)}
          maxLength={500}
        />
      </Modal>

      {/* 新增线路分段弹窗 */}
      <Modal
        open={segmentModalOpen}
        title="新增薪资线路分段"
        okText="保存分段"
        cancelText="取消"
        confirmLoading={segmentSubmitting}
        onOk={handleAddSegment}
        onCancel={() => setSegmentModalOpen(false)}
        destroyOnHidden
      >
        <Form form={segmentForm} layout="vertical">
          <Form.Item name="salary_line" label="目标薪资线路" rules={[{ required: true }]}>
            <Select options={[{ value: 'PROJECT', label: '项目线' }, { value: 'FUNCTIONAL', label: '职能线' }]} />
          </Form.Item>
          <Form.Item name="effective_from" label="分段生效日期" rules={[{ required: true }]}>
            <DatePicker style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="reason" label="跨线说明">
            <Input placeholder="例如：月中由 PA 调岗为 PM 转入职能线" maxLength={255} />
          </Form.Item>
        </Form>
      </Modal>

      {/* 加密证件号维护弹窗 */}
      <Modal
        open={identityModalOpen}
        title="维护员工加密身份证号"
        okText="加密保存"
        cancelText="取消"
        confirmLoading={identitySubmitting}
        onOk={handleSaveIdentity}
        onCancel={() => setIdentityModalOpen(false)}
        destroyOnHidden
      >
        <Form form={identityForm} layout="vertical">
          <Form.Item
            name="id_number"
            label="身份证件号"
            rules={[
              { required: true, message: '请输入完整身份证件号' },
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
          <Form.Item name="reason" label="维护原因">
            <Input placeholder="例如：补录报税证件信息" maxLength={500} />
          </Form.Item>
        </Form>
      </Modal>

      {/* 特殊成本方案弹窗 */}
      <Modal
        open={specialModalOpen}
        title="新增员工特殊成本方案"
        okText="保存方案"
        cancelText="取消"
        mask={{ closable: false }}
        confirmLoading={specialSubmitting}
        onOk={handleCreateSpecialPlan}
        onCancel={() => setSpecialModalOpen(false)}
        destroyOnHidden
      >
        <Form form={specialForm} layout="vertical">
          <Form.Item
            name="plan_name"
            label="方案名称"
            rules={[
              { required: true, whitespace: true, message: '请填写方案名称' },
              { max: 64, message: '方案名称最长 64 字' },
            ]}
          >
            <Input placeholder="例如：魔鬼训练营第1月阶梯成本" maxLength={64} />
          </Form.Item>
          <Form.Item label="标签类型">
            <Segmented
              block
              value={specialLabelMode}
              onChange={val => {
                setSpecialLabelMode(val as 'standard' | 'custom');
                specialForm.setFields([
                  { name: 'label', value: undefined, errors: [] },
                  { name: 'daily_rate', errors: [] },
                ]);
              }}
              options={[
                { label: '选用 16 项标准标签', value: 'standard' },
                { label: '自定义专项标签', value: 'custom' },
              ]}
            />
          </Form.Item>
          {specialLabelMode === 'standard' ? (
            <Form.Item name="label" label="成本标签（16 项标准）" rules={[{ required: true, message: '请选择标准成本标签' }]}>
              <Select
                placeholder="请选择 16 项标准成本标签之一"
                options={COST_GRADE_LABELS_ORDER.map(lbl => ({ value: lbl, label: lbl }))}
              />
            </Form.Item>
          ) : (
            <Form.Item
              name="label"
              label="自定义专项标签"
              rules={[
                { required: true, whitespace: true, message: '请输入自定义专项标签' },
                { max: 64, message: '标签最长 64 字' },
              ]}
            >
              <Input placeholder="例如：魔鬼训练营-M1" maxLength={64} />
            </Form.Item>
          )}
          <Form.Item name="date_range" label="生效起止日期" rules={[{ required: true, message: '请选择生效起止日期' }]}>
            <DateRangePicker style={{ width: '100%' }} placeholder={['开始日期', '结束日期']} />
          </Form.Item>
          <Form.Item
            name="daily_rate"
            label={specialLabelMode === 'custom' ? '特殊日单价（元/人天，必填）' : '特殊日单价（元/人天，选填）'}
            rules={
              specialLabelMode === 'custom'
                ? [{ required: true, message: '自定义专项标签必须填写大于 0 的特殊日单价' }]
                : undefined
            }
          >
            <InputNumber
              min={0.01}
              precision={2}
              style={{ width: '100%' }}
              placeholder={
                specialLabelMode === 'custom'
                  ? '必填：大于 0，最多两位小数（如 220.00）'
                  : '选填：留空则自动取该档标准月日成本'
              }
            />
          </Form.Item>
          <Form.Item name="note" label="说明">
            <Input.TextArea rows={2} maxLength={500} placeholder="有效期内优先于常规自动定级，到期自动回退或取消" />
          </Form.Item>
        </Form>
      </Modal>

      {/* 停用特殊成本方案弹窗 */}
      <Modal
        open={Boolean(deactivateTarget)}
        title={`停用特殊成本方案${deactivateTarget ? ` · ${deactivateTarget.plan_name}` : ''}`}
        okText="确认停用"
        cancelText="取消"
        okButtonProps={{ danger: true, disabled: deactivateError?.status === 409 }}
        confirmLoading={deactivateSubmitting}
        mask={{ closable: false }}
        onOk={() => void handleDeactivateSpecialPlan()}
        onCancel={() => {
          if (!deactivateSubmitting) setDeactivateTarget(null);
        }}
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="warning"
            showIcon
            title="停用后将按员工当前部门归属自动回退最新常规标准（若已转入职能部门则自动取消标签），并触发项目成本重算。"
          />
          {deactivateError && (
            <Alert
              type="error"
              showIcon
              title={deactivateError.message}
              action={
                deactivateError.status === 409 && detail ? (
                  <Button
                    size="small"
                    onClick={() => {
                      setDeactivateTarget(null);
                      loadDetail(detail.person_id, asOf);
                    }}
                  >
                    刷新
                  </Button>
                ) : undefined
              }
            />
          )}
          <Input.TextArea
            aria-label="停用原因"
            rows={3}
            maxLength={200}
            showCount
            disabled={deactivateSubmitting || deactivateError?.status === 409}
            placeholder="必填：请填写停用原因（例如：提前结束培养计划转常规交付）"
            value={deactivateReason}
            onChange={e => setDeactivateReason(e.target.value)}
          />
        </Space>
      </Modal>

      {detail && (
        <CostGradeTimelineDrawer
          open={timelineOpen}
          personId={detail.person_id}
          personName={detail.person_name}
          onClose={() => setTimelineOpen(false)}
        />
      )}

      {/* 受控查看明文弹窗 */}
      <Modal
        open={revealModalOpen}
        title="受控查看敏感明文（强审计）"
        okText="确认查看明文"
        cancelText="取消"
        confirmLoading={revealSubmitting}
        onOk={handleRevealPlaintext}
        onCancel={() => setRevealModalOpen(false)}
        destroyOnHidden
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          title="本次明文查看操作将立即写入薪资敏感审计日志（含操作人、时间、人员与查看原因），请注意保密。"
        />
        <Input.TextArea
          rows={2}
          placeholder="必填：请输入查看明文的业务原因"
          value={revealReason}
          onChange={e => setRevealReason(e.target.value)}
          maxLength={500}
        />
      </Modal>

      <Modal
        open={retentionModalOpen}
        centered
        title="维护稳岗补贴"
        okText="保存"
        cancelText="取消"
        confirmLoading={retentionSubmitting}
        onCancel={() => {
          if (!retentionSubmitting) setRetentionModalOpen(false);
        }}
        onOk={async () => {
          if (!detail) return;
          try {
            const values = await retentionForm.validateFields();
            setRetentionSubmitting(true);
            setRetentionError(null);
            await payrollApi.updateRetentionSubsidy(detail.person_id, {
              active: Boolean(values.active),
              amount: Number(values.amount ?? 500).toFixed(2),
              effective_month: values.effective_month
                ? values.effective_month.startOf('month').format('YYYY-MM-DD')
                : null,
              cancelled_month: values.cancelled_month
                ? values.cancelled_month.startOf('month').format('YYYY-MM-DD')
                : null,
              note: (values.note || '').trim(),
              expected_version: detail.version,
            });
            message.success('稳岗补贴状态已更新');
            setRetentionModalOpen(false);
            await loadDetail(detail.person_id, asOf);
            onChanged();
            void loadAuditLogs(detail.person_id);
          } catch (err) {
            if (err && typeof err === 'object' && 'errorFields' in err) return;
            setRetentionError(err instanceof Error ? err.message : '保存稳岗补贴失败');
          } finally {
            setRetentionSubmitting(false);
          }
        }}
        destroyOnHidden
      >
        {retentionError && <Alert type="error" showIcon title={retentionError} style={{ marginBottom: 12 }} />}
        <Form form={retentionForm} layout="vertical" disabled={retentionSubmitting}>
          <Form.Item name="active" label="稳岗补贴生效状态" valuePropName="checked">
            <Switch checkedChildren="生效中" unCheckedChildren="未生效" />
          </Form.Item>
          <Form.Item
            name="amount"
            label="月度稳岗补贴金额（元/月）"
            rules={[{ required: true, message: '请输入稳岗补贴金额' }]}
          >
            <InputNumber min={0} step={50} precision={2} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="effective_month" label="生效月份（可选）">
            <DatePicker picker="month" style={{ width: '100%' }} placeholder="请选择生效月份" />
          </Form.Item>
          <Form.Item name="cancelled_month" label="停发月份（可选）">
            <DatePicker picker="month" style={{ width: '100%' }} placeholder="如取消稳岗补贴可填写停发月份" />
          </Form.Item>
          <Form.Item name="note" label="变更说明">
            <Input.TextArea rows={2} maxLength={255} placeholder="请填写本次调整原因或依据" />
          </Form.Item>
        </Form>
      </Modal>

      {detail && (
        <PayrollCardSwitchModal
          open={cardModalOpen}
          personId={detail.person_id}
          personName={detail.person_name}
          cards={detail.bank_cards}
          entrypoint="PAYROLL_PROFILE"
          onClose={() => setCardModalOpen(false)}
          onSwitched={() => {
            loadDetail(detail.person_id, asOf);
            onChanged();
            loadAuditLogs(detail.person_id);
          }}
        />
      )}
    </>
  );
}
