import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../../app/AppRoutes';
import { buildNavigation } from '../../app/navigation';
import type { Capabilities } from '../projects/api';
import { AttendanceFusionPage } from './AttendanceFusionPage';

const get = vi.fn();
const post = vi.fn();

vi.mock('../../shared/api/client', () => ({
  csrfCookie: () => 'test-csrf',
  erpApi: {
    GET: (...args: unknown[]) => get(...args),
    POST: (...args: unknown[]) => post(...args),
  },
}));

function ok<T>(data: T) {
  return { data, error: undefined, response: new Response(null, { status: 200 }) };
}

const baseCapabilities: Capabilities = {
  permissions_mode: 'GRANULAR',
  can_view_projects: true,
  can_manage_project_signing: false,
  view_permission_management: false,
  manage_permission_management: false,
  operations: {
    'hr.view_people': true,
    'annotation.view_project': true,
  },
} as unknown as Capabilities;

const fusionCapabilities: Capabilities = {
  ...baseCapabilities,
  operations: {
    ...baseCapabilities.operations,
    'payroll.view_attendance_fusion': true,
    'payroll.manage_attendance_fusion': true,
  },
};

const sessionUser = { id: 1, username: 'hr-payroll', display_name: '薪酬专员' } as never;

describe('Payroll Phase 1 Loop 3 Frontend', () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
  });

  it('hides attendance fusion menu and blocks /payroll/attendance-fusion before mount without permission', () => {
    const nav = buildNavigation({ capabilities: baseCapabilities, canReadAudit: false });
    expect(nav.some(item => item.key === 'payroll-management')).toBe(false);

    render(
      <AppRoutes
        path="/payroll/attendance-fusion"
        user={sessionUser}
        capabilities={baseCapabilities}
        capabilitiesFailed={false}
        canReadAudit={false}
        navigate={vi.fn()}
      />,
    );
    expect(get).not.toHaveBeenCalled();
    expect(screen.getByText(/无权|没有权限|禁止/)).toBeInTheDocument();
  });

  it('exposes 月度考勤核对 under 薪资管理 when payroll.view_attendance_fusion is granted', () => {
    const nav = buildNavigation({ capabilities: fusionCapabilities, canReadAudit: false });
    const group = nav.find(item => item.key === 'payroll-management');
    expect(group?.label).toBe('薪资管理');
    expect(group?.children?.map(c => c.key)).toContain('/payroll/attendance-fusion');
    expect(group?.children?.find(c => c.key === '/payroll/attendance-fusion')?.label).toBe('月度考勤核对');
  });

  it('renders grouped precheck issues, Rule 8 17-item drawer, cross-line reward tags, and explicit error alerts', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/attendance-fusion/overview') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            cycle_id: 1,
            status: 'EXCEPTIONS_PENDING',
            version: 2,
            required_work_days: '21.00',
            calendar_ready: true,
            calendar_missing_days: [],
            last_precheck_at: '2026-12-04T09:00:00+08:00',
            blocking_issue_count: 2,
            warning_issue_count: 1,
            baseline_frozen_at: '2026-12-04T09:10:00+08:00',
            baseline_mode: 'MANUAL',
            pending_late_review_count: 0,
            sealed_at: null,
            fusion_generated_at: '2026-12-08T10:00:00+08:00',
            fusion_row_count: 1,
            latest_push: null,
            latest_functional_import: null,
            can_manage: true,
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/precheck/issues') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            cycle_status: 'EXCEPTIONS_PENDING',
            run_seq: 1,
            last_precheck_at: '2026-12-04T09:00:00+08:00',
            blocking_count: 1,
            warning_count: 1,
            normal_count: 0,
            groups: [
              {
                rule_code: 'RULE_8',
                rule_label: '规则8：同名多工号核验',
                blocking_count: 1,
                warning_count: 0,
                normal_count: 0,
                total_count: 1,
                items: [
                  {
                    id: 101,
                    rule_code: 'RULE_8',
                    rule_label: '规则8：同名多工号核验',
                    severity: 'BLOCKING',
                    issue_type: 'same_name_inactive_emp_no',
                    owner_pm_id: 10,
                    owner_pm_name: '王经理',
                    person_id: 21,
                    project_id: 5,
                    row_location: '第9行',
                    employee_no: 'MCE30100',
                    employee_name: '陈同名',
                    project_code: 'PRJ-01',
                    project_name: '测试项目',
                    summary: '未使用主库在职编号',
                    details: {
                      submitted_employee_no: 'MCE30100',
                      submitted_name: '陈同名',
                      owner_pm_name: '王经理',
                      row_location: '第9行',
                      project_code: 'PRJ-01',
                      project_name: '测试项目',
                      submitted_person_id: 21,
                      submitted_employment_status: 'LEFT',
                      submitted_department: '标注部',
                      submitted_position: '标注员',
                      submitted_hire_date: '2025-01-01',
                      submitted_id_masked: '510104********1234',
                      same_name_count: 2,
                      active_employee_nos: ['MCE30101'],
                      peer_records: [
                        {
                          person_id: 22,
                          employee_no: 'MCE30101',
                          employment_status: 'EMPLOYED',
                          department_name: '标注部',
                          position_name: '标注员',
                          id_number_masked: '510104********1234',
                        },
                      ],
                      id_comparison_result: 'SAME_ID',
                      tri_state_verdict: 'SAME_PERSON_NON_ACTIVE_ERROR',
                    },
                    is_resolved: false,
                    resolved_note: '',
                    created_at: '2026-12-04T09:00:00Z',
                  },
                ],
              },
            ],
            items: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/baseline/diff') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            baseline_frozen: true,
            baseline_frozen_at: '2026-12-04T09:10:00+08:00',
            added_count: 0,
            removed_count: 0,
            modified_count: 1,
            unchanged_count: 0,
            total_count: 1,
            pending_late_changes: [],
            items: [
              {
                key: '10:5:0:21',
                diff_status: 'MODIFIED',
                owner_pm_name: '王经理',
                project_code: 'PRJ-01',
                project_name: '测试项目',
                person_id: 21,
                employee_no: 'MCE31003',
                person_name: '修正员甲',
                baseline: { attendance_days: '18.000' },
                current: { attendance_days: '20.000' },
                changed_fields: [
                  { field: 'attendance_days', label: '出勤总天数', before: '18.000', after: '20.000' },
                ],
              },
            ],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/functional/imports') {
        return Promise.resolve(ok({ items: [] }));
      }
      return Promise.resolve(
        ok({
          month: '2026-11',
          cycle_status: 'EXCEPTIONS_PENDING',
          total: 1,
          offset: 0,
          limit: 20,
          items: [
            {
              id: 1,
              person_id: 10,
              employee_no: 'MCE32001',
              person_name: '职能PM',
              employment_status: 'EMPLOYED',
              department_name: '项目管理部',
              position_name: '项目经理',
              salary_line: 'FUNCTIONAL',
              line_segments: [],
              required_work_days: '21.00',
              project_attendance_days: '0.000',
              discarded_project_attendance_days: '4.000',
              feishu_workday_days: '19.000',
              feishu_overtime_hours: '24.000',
              converted_overtime_days: '3.0000',
              total_attendance_days: '22.0000',
              effective_overtime_days: '1.0000',
              leave_annual_days: '1.000',
              leave_comp_off_days: '0.000',
              leave_sick_days: '0.500',
              leave_personal_days: '0.000',
              leave_statutory_days: '0.000',
              leave_other_days: '0.000',
              project_performance_amount: '2000.00',
              project_extra_amount: '300.00',
              cross_line_reward_retained: true,
              functional_source: 'FEISHU_API',
              project_details: [],
              feishu_details: {
                source: 'FEISHU_API',
                daily: [
                  { date: '2026-11-02', status: 'Normal', values: { hours: '8' } },
                  { date: '2026-11-07', status: 'NoNeedCheck' },
                ],
                overtimes: [
                  {
                    instance_code: 'OT-01',
                    serial_number: '202611200001',
                    start_date: '2026-11-20',
                    end_date: '2026-11-22',
                    hours: '24.000',
                    overtime_type: '周末加班',
                    reason: '版本上线支持',
                  },
                ],
                leaves: [
                  {
                    instance_code: 'LV-01',
                    serial_number: '202611050001',
                    leave_type: '年假',
                    category: 'annual',
                    start_date: '2026-11-05',
                    end_date: '2026-11-05',
                    days: '1.000',
                  },
                ],
              },
              anomaly_flags: [],
              diff_status: 'UNCHANGED',
              updated_at: '2026-12-08T10:00:00Z',
            },
          ],
        }),
      );
    });

    post.mockResolvedValueOnce({
      data: undefined,
      error: { detail: '源表读取异常：缺少企业工作日历' },
      response: new Response(null, { status: 422 }),
    });

    render(<AttendanceFusionPage />);

    // 规则 8 分组与 17 项明细抽屉（校验中文化标签，不再暴露英文枚举）
    expect(await screen.findByText('规则8：同名多工号核验')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看17项明细' }));
    expect(await screen.findByText('规则 8：同名多工号 17 项完整核验明细')).toBeInTheDocument();
    expect(screen.getAllByText('MCE30101').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('已离职')).toBeInTheDocument();
    expect(screen.getByText('在职')).toBeInTheDocument();
    expect(screen.getByText('身份证号一致')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));

    // 点击开始核查默认携带 scan_live_sheets: true，失败时必须显式提示，不可静默吞错
    fireEvent.click(screen.getByRole('button', { name: '开始核查' }));
    expect(await screen.findByText('源表读取异常：缺少企业工作日历')).toBeInTheDocument();
    expect(post).toHaveBeenCalledWith(
      '/api/v1/payroll/attendance-fusion/precheck/run',
      expect.objectContaining({
        body: expect.objectContaining({ scan_live_sheets: true }),
      }),
    );

    // 切换至「月度考勤汇总表」验证跨线保留奖励与飞书下钻明细
    fireEvent.click(screen.getByRole('tab', { name: '月度考勤汇总表' }));
    await waitFor(() => expect(screen.getByText('职能PM')).toBeInTheDocument());
    expect(screen.getByText('跨线保留奖励')).toBeInTheDocument();
    expect(screen.getByText('已剔除 4 天')).toBeInTheDocument();

    // 打开明细抽屉，验证飞书加班、请假与每日打卡明细渲染及 2 位小数飞书工作日（R26-02）
    expect(screen.getByText('19.00')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看明细' }));
    expect(await screen.findByText('飞书加班审批明细（1 条）')).toBeInTheDocument();
    expect(screen.getByText('版本上线支持')).toBeInTheDocument();
    expect(screen.getByText('飞书请假分类明细（1 条 · 原值保留不做工资换算）')).toBeInTheDocument();
    expect(screen.getByText('19.00 天')).toBeInTheDocument();
    expect(screen.queryByText('下钻明细')).not.toBeInTheDocument();
    expect(screen.getByText('正常打卡')).toBeInTheDocument();
    expect(screen.getByText('免打卡/休息日')).toBeInTheDocument();
  });

  it('Wave 1 #1: caps daily hours at 8h and translates all Feishu English status/check results in fusion drawer', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/attendance-fusion/overview') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            cycle_id: 2,
            status: 'FUSED',
            version: 1,
            required_work_days: '21.00',
            calendar_ready: true,
            calendar_missing_days: [],
            last_precheck_at: '2026-12-04T09:00:00+08:00',
            blocking_issue_count: 0,
            warning_issue_count: 0,
            baseline_frozen_at: '2026-12-04T09:10:00+08:00',
            baseline_mode: 'MANUAL',
            pending_late_review_count: 0,
            sealed_at: null,
            fusion_generated_at: '2026-12-08T10:00:00+08:00',
            fusion_row_count: 1,
            latest_push: null,
            latest_functional_import: null,
            can_manage: true,
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/precheck/issues') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            cycle_status: 'FUSED',
            run_seq: 1,
            last_precheck_at: '2026-12-04T09:00:00+08:00',
            blocking_count: 0,
            warning_count: 0,
            normal_count: 0,
            groups: [],
            items: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/baseline/diff') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            baseline_frozen: true,
            baseline_frozen_at: '2026-12-04T09:10:00+08:00',
            added_count: 0,
            removed_count: 0,
            modified_count: 0,
            unchanged_count: 0,
            total_count: 0,
            pending_late_changes: [],
            items: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/functional/imports') {
        return Promise.resolve(ok({ items: [] }));
      }
      return Promise.resolve(
        ok({
          month: '2026-11',
          cycle_status: 'FUSED',
          total: 1,
          offset: 0,
          limit: 20,
          items: [
            {
              id: 2,
              person_id: 11,
              employee_no: 'MCE32009',
              person_name: '考勤翻译测试',
              employment_status: 'EMPLOYED',
              department_name: '运营部',
              position_name: '运营专员',
              salary_line: 'FUNCTIONAL',
              line_segments: [],
              required_work_days: '21.00',
              project_attendance_days: '0.000',
              discarded_project_attendance_days: '0.000',
              feishu_workday_days: '17.000',
              feishu_overtime_hours: '0.000',
              converted_overtime_days: '0.0000',
              total_attendance_days: '17.0000',
              effective_overtime_days: '0.0000',
              leave_annual_days: '0.000',
              leave_comp_off_days: '0.000',
              leave_sick_days: '0.000',
              leave_personal_days: '0.000',
              leave_statutory_days: '0.000',
              leave_other_days: '0.000',
              project_performance_amount: '0.00',
              project_extra_amount: '0.00',
              cross_line_reward_retained: false,
              functional_source: 'FEISHU_API',
              project_details: [],
              feishu_details: {
                source: 'FEISHU_API',
                daily: [
                  {
                    date: '2026-11-01',
                    status: 'SeriousLate',
                    values: { hours: '9.848', check_in_result: 'SeriousLate', check_out_result: 'Normal' },
                  },
                  {
                    date: '2026-11-02',
                    status: 'NotSigned',
                    values: { hours: '7.500', check_in_result: 'NotSigned', check_out_result: 'Lack' },
                  },
                  {
                    date: '2026-11-03',
                    status: 'Todo',
                    values: { check_in_result: 'Todo', check_out_result: 'Todo' },
                  },
                  {
                    date: '2026-11-04',
                    status: 'Outside',
                    values: { hours: '8.000', check_in_result: 'Outside', check_out_result: 'Normal' },
                  },
                  {
                    date: '2026-11-05',
                    status: 'Holiday',
                    values: { check_in_result: 'NoNeedCheck', check_out_result: 'NoNeedCheck' },
                  },
                  {
                    date: '2026-11-06',
                    status: 'Lack',
                    values: { check_in_result: 'Lack' },
                  },
                  {
                    date: '2026-11-07',
                    status: 'BusinessTrip',
                    values: { hours: '   ', note: '  ', check_in_result: '', check_out_result: 'OnDuty' },
                  },
                  {
                    date: '2026-11-08',
                    status: 'Invalid',
                    values: { check_out_result: 'Invalid' },
                  },
                ],
                overtimes: [],
                leaves: [],
              },
              anomaly_flags: [],
              diff_status: 'UNCHANGED',
              updated_at: '2026-12-08T10:00:00Z',
            },
          ],
        }),
      );
    });

    render(<AttendanceFusionPage />);
    fireEvent.click(await screen.findByRole('tab', { name: '月度考勤汇总表' }));
    await waitFor(() => expect(screen.getByText('考勤翻译测试')).toBeInTheDocument());
    expect(screen.getByText('17.00')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看明细' }));

    expect(await screen.findByText('严重迟到（不二次扣减）')).toBeInTheDocument();
    expect(screen.getByText('未打卡')).toBeInTheDocument();
    expect(screen.getAllByText('待打卡').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('外勤打卡')).toBeInTheDocument();
    expect(screen.getByText('节假日')).toBeInTheDocument();
    expect(screen.getByText('免打卡/休息日')).toBeInTheDocument();
    expect(screen.getByText('缺卡（不二次扣减）')).toBeInTheDocument();
    expect(screen.getByText('缺卡')).toBeInTheDocument();
    expect(screen.getByText('出差')).toBeInTheDocument();
    expect(screen.getByText('出勤')).toBeInTheDocument();
    expect(screen.getAllByText('无效').length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText('8 小时').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('7.5 小时')).toBeInTheDocument();
    expect(screen.queryByText(/SeriousLate|NotSigned|NoNeedCheck|9\.848|Outside|Holiday|BusinessTrip|OnDuty|Invalid|\bTodo\b|\bLack\b/)).not.toBeInTheDocument();
  });

  function mockEmptyFusion() {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/attendance-fusion/overview') {
        return Promise.resolve(
          ok({
            month: '2026-08',
            cycle_id: null,
            status: 'COLLECTING',
            version: 0,
            required_work_days: '21.00',
            calendar_ready: true,
            calendar_missing_days: [],
            last_precheck_at: null,
            blocking_issue_count: 0,
            warning_issue_count: 0,
            baseline_frozen_at: null,
            baseline_mode: '',
            pending_late_review_count: 0,
            sealed_at: null,
            fusion_generated_at: null,
            fusion_row_count: 0,
            latest_push: null,
            latest_functional_import: null,
            can_manage: true,
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/precheck/issues') {
        return Promise.resolve(
          ok({
            month: '2026-08',
            cycle_status: 'COLLECTING',
            run_seq: 0,
            last_precheck_at: null,
            blocking_count: 0,
            warning_count: 0,
            normal_count: 0,
            groups: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/baseline/diff') {
        return Promise.resolve(
          ok({
            month: '2026-08',
            baseline_frozen: false,
            baseline_frozen_at: null,
            added_count: 0,
            modified_count: 0,
            removed_count: 0,
            unchanged_count: 0,
            pending_late_changes: [],
            items: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/functional/imports') {
        return Promise.resolve(
          ok({
            month: '2026-08',
            items: [
              {
                id: 91,
                source_kind: 'FEISHU_MANUAL_REREAD',
                version: 1,
                filename: 'feishu-reread-2026-08',
                row_count: 10,
                matched_count: 10,
                error_count: 0,
                actor_name: '薪酬专员',
                note: '测试重读',
                created_at: '2026-12-16T08:36:09.883716+00:00',
                errors: [],
              },
            ],
          }),
        );
      }
      return Promise.resolve(ok({ month: '2026-08', total: 0, items: [] }));
    });
  }

  it('discards an unsubmitted file and its note when closing the resigned import', async () => {
    mockEmptyFusion();
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <AttendanceFusionPage />
      </ConfigProvider>,
    );
    await screen.findByText(/尚未核查本月考勤/);
    fireEvent.click(screen.getByRole('tab', { name: '飞书打卡与离职补录' }));
    const open = () => fireEvent.click(screen.getByRole('button', { name: '导入历史离职考勤表' }));
    open();
    const submit = await screen.findByRole('button', { name: '开始校验并导入' });
    expect(submit).toBeDisabled();
    const file = new File(['测试'], 'discarded.csv', { type: 'text/csv' });
    const input = document.querySelector<HTMLInputElement>('input[type=file]');
    if (!input) throw new Error('缺少文件选择框');
    fireEvent.change(input, { target: { files: [file] } });
    await screen.findByText(file.name);
    fireEvent.change(screen.getByPlaceholderText(/导入说明/), { target: { value: '取消本次' } });
    expect(submit).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    open();
    expect(await screen.findByRole('button', { name: '开始校验并导入' })).toBeDisabled();
    expect(screen.queryByText(file.name)).toBeNull();
    expect(screen.getByPlaceholderText(/导入说明/)).toHaveValue('');
  });

  it('disables fusion export when fusion_row_count is 0 and formats functional import created_at in Beijing time', async () => {
    mockEmptyFusion();
    render(<AttendanceFusionPage />);
    await screen.findByText(/尚未核查本月考勤/);

    // 飞书打卡与离职补录操作时间列应转为北京时间 YYYY-MM-DD HH:mm，不展示 UTC ISO
    fireEvent.click(screen.getByRole('tab', { name: '飞书打卡与离职补录' }));
    expect(await screen.findByText('2026-12-16 16:36')).toBeInTheDocument();
    expect(screen.queryByText(/08:36:09/)).not.toBeInTheDocument();

    // 未生成月度考勤汇总表时，导出按钮禁用，不触发 404/409 空导出
    fireEvent.click(screen.getByRole('tab', { name: '月度考勤汇总表' }));
    const exportBtn = await screen.findByRole('button', { name: '导出月度考勤汇总表' });
    expect(exportBtn).toBeDisabled();
    fireEvent.click(exportBtn);
    expect(post).not.toHaveBeenCalled();
  });

  it('clears cancelled resigned import file across reopen and month change (S17)', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/attendance-fusion/overview') {
        return Promise.resolve(
          ok({
            month: '2026-08',
            cycle_id: null,
            status: 'COLLECTING',
            version: 0,
            required_work_days: '21.00',
            calendar_ready: true,
            calendar_missing_days: [],
            last_precheck_at: null,
            blocking_issue_count: 0,
            warning_issue_count: 0,
            baseline_frozen_at: null,
            baseline_mode: '',
            pending_late_review_count: 0,
            sealed_at: null,
            fusion_generated_at: null,
            fusion_row_count: 0,
            latest_push: null,
            latest_functional_import: null,
            can_manage: true,
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/precheck/issues') {
        return Promise.resolve(
          ok({
            month: '2026-08',
            cycle_status: 'COLLECTING',
            run_seq: 0,
            last_precheck_at: null,
            blocking_count: 0,
            warning_count: 0,
            normal_count: 0,
            groups: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/baseline/diff') {
        return Promise.resolve(
          ok({
            month: '2026-08',
            baseline_frozen: false,
            baseline_frozen_at: null,
            added_count: 0,
            modified_count: 0,
            removed_count: 0,
            unchanged_count: 0,
            pending_late_changes: [],
            items: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/functional/imports') {
        return Promise.resolve(ok({ month: '2026-08', items: [] }));
      }
      return Promise.resolve(ok({ month: '2026-08', total: 0, items: [] }));
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <AttendanceFusionPage />
      </ConfigProvider>,
    );
    await screen.findByText(/尚未核查本月考勤/);
    fireEvent.click(screen.getByRole('tab', { name: '飞书打卡与离职补录' }));
    fireEvent.click(await screen.findByRole('button', { name: '导入历史离职考勤表' }));
    await screen.findByText('开始校验并导入');

    const file = new File(['员工编号,工作日出勤天数\nMCE101,10\n'], 'cancelled.csv', {
      type: 'text/csv',
    });
    const input = document.querySelector('input[type=file]')!;
    fireEvent.change(input, { target: { files: [file] } });
    expect(await screen.findByText('cancelled.csv')).toBeInTheDocument();

    // 取消后切换月份再重新打开，旧文件必须清空且确认按钮禁用，不得携带旧文件提交
    fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    const picker = document.querySelector('.ant-picker input') as HTMLInputElement;
    const prevMonth = picker.value;
    fireEvent.mouseDown(picker);
    fireEvent.focus(picker);
    fireEvent.click(picker);
    await waitFor(() => expect(document.querySelector('.mmos-calendar-popup .ant-picker-month-panel td[title]')).toBeTruthy());
    const nextMonthCell = Array.from(
      document.querySelectorAll('.ant-picker-month-panel td[title]'),
    ).find(el => el.getAttribute('title') !== prevMonth)!;
    fireEvent.click(nextMonthCell);
    await waitFor(() => expect(picker.value).not.toEqual(prevMonth));

    fireEvent.click(await screen.findByRole('button', { name: '导入历史离职考勤表' }));
    const confirmBtn = (await screen.findByRole('button', { name: '开始校验并导入' })) as HTMLButtonElement;
    expect(confirmBtn).toBeDisabled();
    expect(screen.queryByText('cancelled.csv')).not.toBeInTheDocument();

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ error_count: 0, matched_count: 1, version: 1 })),
    );
    try {
      fireEvent.click(confirmBtn);
      expect(fetchSpy).not.toHaveBeenCalled();
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it('does not render green precheck passed banner when company calendar is incomplete', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/attendance-fusion/overview') {
        return Promise.resolve(
          ok({
            month: '2026-12',
            status: 'COLLECTING',
            version: 1,
            calendar_ready: false,
            calendar_working_days: 0,
            calendar_missing_days: ['2026-12-01', '2026-12-02'],
            precheck_run_seq: 1,
            last_precheck_at: '2026-12-17T10:00:00+08:00',
            blocking_issue_count: 0,
            warning_issue_count: 0,
            pending_late_review_count: 0,
            baseline_frozen: false,
            baseline_frozen_at: null,
            sealed_at: null,
            fusion_generated_at: null,
            fusion_row_count: 0,
            latest_push: null,
            latest_functional_import: null,
            can_manage: true,
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/precheck/issues') {
        return Promise.resolve(
          ok({
            month: '2026-12',
            cycle_status: 'COLLECTING',
            run_seq: 1,
            last_precheck_at: '2026-12-17T10:00:00+08:00',
            blocking_count: 0,
            warning_count: 0,
            normal_count: 0,
            groups: [],
            items: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/baseline/diff') {
        return Promise.resolve(
          ok({
            month: '2026-12',
            baseline_frozen: false,
            baseline_frozen_at: null,
            added_count: 0,
            modified_count: 0,
            removed_count: 0,
            unchanged_count: 0,
            pending_late_changes: [],
            items: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/functional/imports') {
        return Promise.resolve(ok({ month: '2026-12', items: [] }));
      }
      return Promise.resolve(ok({ month: '2026-12', total: 0, items: [] }));
    });

    render(<AttendanceFusionPage />);
    expect(await screen.findByText(/企业工作日历尚未配置完整/)).toBeInTheDocument();
    expect(await screen.findByText(/请先补齐 .* 企业工作日历后再执行核查与封口/)).toBeInTheDocument();
    expect(screen.queryByText(/考勤核查已通过/)).not.toBeInTheDocument();
  });

  it('allows confirming WARNING precheck issues with 确认已复核 button', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/attendance-fusion/overview') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            cycle_id: 1,
            status: 'EXCEPTIONS_PENDING',
            version: 2,
            required_work_days: '21.00',
            calendar_ready: true,
            calendar_missing_days: [],
            last_precheck_at: '2026-12-04T09:00:00+08:00',
            blocking_issue_count: 0,
            warning_issue_count: 1,
            baseline_frozen_at: null,
            baseline_mode: 'MANUAL',
            pending_late_review_count: 0,
            sealed_at: null,
            fusion_generated_at: null,
            fusion_row_count: 0,
            latest_push: null,
            latest_functional_import: null,
            can_manage: true,
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/precheck/issues') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            cycle_status: 'EXCEPTIONS_PENDING',
            run_seq: 1,
            last_precheck_at: '2026-12-04T09:00:00+08:00',
            blocking_count: 0,
            warning_count: 1,
            normal_count: 0,
            groups: [
              {
                rule_code: 'RULE_7',
                rule_label: '规则7：出勤天数异常预警',
                blocking_count: 0,
                warning_count: 1,
                normal_count: 0,
                total_count: 1,
                items: [
                  {
                    id: 202,
                    rule_code: 'RULE_7',
                    rule_label: '规则7：出勤天数异常预警',
                    severity: 'WARNING',
                    issue_type: 'attendance_high_warning',
                    owner_pm_id: 10,
                    owner_pm_name: '王经理',
                    person_id: 31,
                    project_id: 5,
                    row_location: '第3行',
                    employee_no: 'MCE30200',
                    employee_name: '预警测试员',
                    project_code: 'PRJ-01',
                    project_name: '测试项目',
                    summary: '单月出勤偏高请复核',
                    details: {},
                    is_resolved: false,
                    resolved_note: '',
                    resolved_at: null,
                    resolved_by_name: null,
                  },
                ],
              },
            ],
            items: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/baseline/diff') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            baseline_frozen: false,
            baseline_frozen_at: null,
            added_count: 0,
            modified_count: 0,
            removed_count: 0,
            unchanged_count: 0,
            pending_late_changes: [],
            items: [],
          }),
        );
      }
      if (path === '/api/v1/payroll/attendance-fusion/functional/imports') {
        return Promise.resolve(ok({ month: '2026-11', items: [] }));
      }
      return Promise.resolve(ok({ month: '2026-11', total: 0, items: [] }));
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <AttendanceFusionPage />
      </ConfigProvider>,
    );
    expect(await screen.findByText('预警测试员')).toBeInTheDocument();
    const confirmBtn = screen.getByRole('button', { name: '确认已复核' });
    expect(confirmBtn).toBeInTheDocument();
    fireEvent.click(confirmBtn);
    expect(await screen.findByText('确认已复核预检预警')).toBeInTheDocument();
    expect(screen.getByText(/仅标记当月预警已人工知悉并留存审计记录/)).toBeInTheDocument();
  });
});
