import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { hrApi } from './api';
import { PersonAttendanceRecords } from './PersonAttendanceRecords';

vi.mock('./api', () => ({
  hrApi: {
    personAttendance: vi.fn(),
    personDailyRecords: vi.fn(),
    refreshPersonAttendance: vi.fn(),
    personAttendanceApprovals: vi.fn(),
  },
}));

beforeEach(() => {
  vi.resetAllMocks();
});

it('HXFP-153/172/175: 展示计算原值、失败保留截至时间与历史批次逐日明细', async () => {
  vi.mocked(hrApi.personAttendance).mockResolvedValue({
    can_refresh: true,
    state: 'AVAILABLE',
    month: '2026-11',
    total_hours: '1.001',
    total_days: '0.125',
    raw_total_hours: '1.001',
    raw_total_days: '0.125125',
    read_at: '2026-12-03T05:00:00+08:00',
    source: 'FEISHU_PERSONAL_ATTENDANCE',
    failure_reason: 'attendance_duration_unmapped',
    last_attempt_at: '2026-12-03T07:00:00+08:00',
    last_success_at: '2026-12-03T05:00:00+08:00',
    daily: [
      {
        date: '2026-11-01',
        status: 'Normal',
        values: {
          hours: '1.001',
          check_in_at: '2026-11-01T09:58:00+08:00',
          check_out_at: '2026-11-01T19:07:32+08:00',
          check_in_result: 'Normal',
          check_out_result: 'Normal',
        },
      },
      {
        date: '2026-11-02',
        status: 'NoNeedCheck',
        values: { check_in_result: 'NoNeedCheck', check_out_result: 'NoNeedCheck' },
      },
    ],
    history: [
      {
        read_at: '2026-12-03T07:00:00+08:00',
        total_hours: null,
        total_days: null,
        raw_total_hours: null,
        raw_total_days: null,
        source: 'FEISHU_PERSONAL_ATTENDANCE',
        read_mode: 'REREAD',
        version: 2,
        state: 'FAILED',
        is_original_snapshot: false,
        failure_reason: 'attendance_duration_unmapped',
        daily: [],
      },
      {
        read_at: '2026-12-03T03:00:00+08:00',
        total_hours: '1.001',
        total_days: '0.125',
        raw_total_hours: '1.001',
        raw_total_days: '0.125125',
        source: 'FEISHU_PERSONAL_ATTENDANCE',
        read_mode: 'PREVIOUS_MONTH',
        version: 1,
        state: 'SUCCESS',
        is_original_snapshot: true,
        failure_reason: null,
        daily: [
      {
        date: '2026-11-01',
        status: 'Normal',
        values: {
          hours: '1.001',
          check_in_at: '2026-11-01T09:58:00+08:00',
          check_out_at: '2026-11-01T19:07:32+08:00',
          check_in_result: 'Normal',
          check_out_result: 'Normal',
        },
      },
      {
        date: '2026-11-02',
        status: 'NoNeedCheck',
        values: { check_in_result: 'NoNeedCheck', check_out_result: 'NoNeedCheck' },
      },
    ],
      },
    ],
  });

  render(<PersonAttendanceRecords personId={7} />);
  expect(await screen.findByText('最近一次读取失败，保留上次成功数据')).toBeVisible();
  expect(screen.getAllByText(/飞书考勤时长字段未映射/).length).toBeGreaterThanOrEqual(2);
  expect(screen.queryByText(/attendance_duration_unmapped/)).toBeNull();
  expect(screen.getAllByText(/0\.125 天（原值 0\.125125 天）/).length).toBeGreaterThanOrEqual(2);
  expect(screen.getByText(/每月3日自动读取 · 3日原始快照/)).toBeVisible();
  expect(screen.getByText('2 天')).toBeVisible();
  expect(screen.getByText('正常')).toBeVisible();
  expect(screen.getByText('无需打卡')).toBeVisible();
  expect(screen.getByText('上班打卡 09:58:00（正常）；下班打卡 19:07:32（正常）；工时 1.001 小时')).toBeVisible();
  expect(screen.getByText('上班：无需打卡；下班：无需打卡')).toBeVisible();
  expect(screen.queryByText(/NoNeedCheck|check_in_result/)).toBeNull();

  const expandBtn = document.querySelector('.ant-table-row-expand-icon:not(.ant-table-row-expand-icon-spaced)');
  expect(expandBtn).not.toBeNull();
  fireEvent.click(expandBtn!);
  expect(await screen.findByRole('table', { name: '批次1每日明细' })).toBeVisible();
});

it('renders uppercase duration units in Chinese and keeps empty overtime type out of type column', async () => {
  vi.mocked(hrApi.personAttendance).mockResolvedValue({
    can_refresh: false,
    state: 'NOT_CONNECTED',
    month: '2026-12',
    total_hours: null,
    total_days: null,
    raw_total_hours: null,
    raw_total_days: null,
    read_at: null,
    source: 'FEISHU_PERSONAL_ATTENDANCE',
    failure_reason: null,
    last_attempt_at: null,
    last_success_at: null,
    daily: [],
    history: [],
  });
  vi.mocked(hrApi.personAttendanceApprovals).mockResolvedValue({
    items: [
      {
        instance_code: 'leave-1',
        serial_number: '202612040001',
        approval_type: 'LEAVE',
        employee_no: 'MCE001',
        person_id: 7,
        person_name: '测试',
        feishu_status: 'APPROVED',
        erp_status: 'OBSERVED',
        metadata_status: 'READ',
        metadata_error_code: '',
        occurred_at: '2026-12-04T01:00:00Z',
        received_at: '2026-12-04T01:00:00Z',
        effective_at: null,
        applied_at: null,
        latest_event_id: 1,
        read_only: true,
        can_retry_execution: false,
        personnel_change_ids: [],
        execution_error: null,
        form_detail: {
          leave_type: '事假',
          duration: '2',
          duration_unit: 'HOUR',
          start_at: '2026-12-04T09:00:00+08:00',
          end_at: '2026-12-04T11:00:00+08:00',
        },
      },
      {
        instance_code: 'ot-1',
        serial_number: '202612040002',
        approval_type: 'OVERTIME',
        employee_no: 'MCE001',
        person_id: 7,
        person_name: '测试',
        feishu_status: 'APPROVED',
        erp_status: 'OBSERVED',
        metadata_status: 'READ',
        metadata_error_code: '',
        occurred_at: '2026-12-04T01:00:00Z',
        received_at: '2026-12-04T01:00:00Z',
        effective_at: null,
        applied_at: null,
        latest_event_id: 2,
        read_only: true,
        can_retry_execution: false,
        personnel_change_ids: [],
        execution_error: null,
        form_detail: {
          duration: '3',
          duration_unit: 'HOUR',
          start_at: '2026-12-04T19:00:00+08:00',
          end_at: '2026-12-04T22:00:00+08:00',
        },
      },
    ],
    count: 2,
    summary: {},
    pending_reads: 0,
    read_failures: 0,
    statistics: { pending: 0, approved: 2, waiting: 0, needs_attention: 0, observed: 2 },
    history_read_state: 'COMPLETED',
    can_backfill: true,
  });

  render(<PersonAttendanceRecords personId={7} />);
  fireEvent.click(await screen.findByRole('tab', { name: '请假记录' }));
  expect(await screen.findByText('事假')).toBeVisible();
  expect(screen.getByText('2 小时')).toBeVisible();
  expect(screen.queryByText(/2 HOUR/)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('tab', { name: '加班记录' }));
  expect(await screen.findByText('3 小时')).toBeVisible();
  expect(screen.queryByText('3小时')).not.toBeInTheDocument();
});

it('translates NO_RECORD status and all attendance failure codes into Chinese without raw code leaks', async () => {
  vi.mocked(hrApi.personAttendance).mockResolvedValue({
    can_refresh: false,
    state: 'AVAILABLE',
    month: '2026-11',
    total_hours: '0',
    total_days: '0',
    raw_total_hours: '0',
    raw_total_days: '0',
    read_at: '2026-11-03T05:00:00+08:00',
    source: 'FEISHU_PERSONAL_ATTENDANCE',
    failure_reason: 'attendance_user_not_authorized',
    last_attempt_at: '2026-11-03T07:00:00+08:00',
    last_success_at: '2026-11-03T05:00:00+08:00',
    daily: [
      {
        date: '2026-11-01',
        status: 'NO_RECORD',
        values: {},
      },
    ],
    history: [
      {
        read_at: '2026-11-03T07:00:00+08:00',
        total_hours: null,
        total_days: null,
        raw_total_hours: null,
        raw_total_days: null,
        source: 'FEISHU_PERSONAL_ATTENDANCE',
        read_mode: 'REREAD',
        version: 2,
        state: 'FAILED',
        is_original_snapshot: false,
        failure_reason: 'attendance_person_mapping_incomplete',
        daily: [],
      },
    ],
  });

  render(<PersonAttendanceRecords personId={7} />);
  expect(await screen.findByText(/飞书考勤应用未获得该人员权限/)).toBeVisible();
  expect(screen.getByText(/缺少飞书账号映射（可能已离职停用或尚未同步飞书账号），暂无法同步考勤/)).toBeVisible();
  expect(screen.getByText('无打卡记录')).toBeVisible();
  expect(screen.queryByText(/attendance_|NO_RECORD/)).toBeNull();
});

it('renders full monthly attendance summary fields and multi-segment punch locations cleanly', async () => {
  vi.mocked(hrApi.personAttendance).mockResolvedValue({
    can_refresh: false,
    state: 'AVAILABLE',
    month: '2026-11',
    total_hours: '160.000',
    total_days: '20.000',
    raw_total_hours: '160',
    raw_total_days: '20',
    summary: {
      actual_days: '20',
      required_days: '21',
      leave_days: '0.5',
      leave_hours: '4',
      overtime_hours: '6',
      late_count: '1',
      early_count: '1',
      lack_count: '1',
      absent_days: '0',
    },
    read_at: '2026-11-30T10:00:00+08:00',
    source: 'FEISHU_PERSONAL_ATTENDANCE',
    failure_reason: null,
    last_attempt_at: '2026-11-30T10:00:00+08:00',
    last_success_at: '2026-11-30T10:00:00+08:00',
    daily: [
      {
        date: '2026-11-01',
        status: 'Early',
        values: {
          hours: '7.500',
          note: '下午提前签退',
          segments: [
            {
              check_in_at: '2026-11-01T09:00:00+08:00',
              check_in_result: 'Normal',
              check_in_location: '渝中办公室',
              check_out_at: '2026-11-01T12:00:00+08:00',
              check_out_result: 'Normal',
            },
            {
              check_in_at: '2026-11-01T13:30:00+08:00',
              check_in_result: 'Normal',
              check_out_at: '2026-11-01T17:30:00+08:00',
              check_out_result: 'Early',
            },
          ],
        },
      },
    ],
    history: [],
  });

  render(<PersonAttendanceRecords personId={7} />);
  expect(await screen.findByText('21 天')).toBeVisible();
  expect(screen.getByText('20 天')).toBeVisible();
  expect(screen.getByText('月度请假天数')).toBeVisible();
  expect(screen.getByText('0.5 天')).toBeVisible();
  expect(screen.getByText('月度加班总时长')).toBeVisible();
  expect(screen.getByText('6 小时')).toBeVisible();
  expect(screen.queryByText('请假时长')).not.toBeInTheDocument();
  expect(screen.queryByText('加班时长')).not.toBeInTheDocument();
  expect(screen.getAllByText('1 次')).toHaveLength(3);
  expect(screen.getByText('0 天')).toBeVisible();
  expect(screen.getByText(/第1段.*渝中办公室.*第2段.*早退.*工时 7\.5 小时.*下午提前签退/)).toBeVisible();
});

it('Wave 1 #4: cleans trailing zeros, shows units, suppresses equal raw values and hides duplicate 实际出勤天数', async () => {
  vi.mocked(hrApi.personAttendance).mockResolvedValue({
    can_refresh: false,
    state: 'AVAILABLE',
    month: '2026-11',
    total_hours: '176.000',
    total_days: '22.000',
    raw_total_hours: '176',
    raw_total_days: '22',
    summary: {
      actual_days: '22.000',
      required_days: '22',
      leave_days: '0',
      overtime_hours: '0',
      absent_days: '0.000',
    },
    read_at: '2026-12-03T03:00:00+08:00',
    source: 'FEISHU_PERSONAL_ATTENDANCE',
    failure_reason: null,
    last_attempt_at: '2026-12-03T03:00:00+08:00',
    last_success_at: '2026-12-03T03:00:00+08:00',
    daily: [
      {
        date: '2026-11-01',
        status: 'Normal',
        values: { hours: '8.000' },
      },
    ],
    history: [
      {
        read_at: '2026-12-03T03:00:00+08:00',
        total_hours: '176.000',
        total_days: '22.000',
        raw_total_hours: '176',
        raw_total_days: '22',
        source: 'FEISHU_PERSONAL_ATTENDANCE',
        read_mode: 'PREVIOUS_MONTH',
        version: 1,
        state: 'SUCCESS',
        is_original_snapshot: true,
        failure_reason: null,
        daily: [],
      },
    ],
  });

  render(<PersonAttendanceRecords personId={7} />);
  expect(await screen.findAllByText('176 小时')).toHaveLength(2);
  expect(screen.getAllByText('22 天').length).toBeGreaterThanOrEqual(2);
  expect(screen.queryByText(/原值/)).not.toBeInTheDocument();
  expect(screen.queryByText('176.000')).not.toBeInTheDocument();
  expect(screen.queryByText('22.000')).not.toBeInTheDocument();
  expect(screen.queryByText(/0\.000/)).not.toBeInTheDocument();
  expect(screen.queryByText('实际出勤天数')).not.toBeInTheDocument();
  expect(screen.getByText('工时 8 小时')).toBeVisible();
});

it('always displays 月度请假天数 and 月度加班总时长 with 0 defaults and non-zero values', async () => {
  vi.mocked(hrApi.personAttendance).mockResolvedValueOnce({
    can_refresh: false,
    state: 'AVAILABLE',
    month: '2026-11',
    total_hours: '136.000',
    total_days: '17.000',
    raw_total_hours: '136',
    raw_total_days: '17',
    read_at: '2026-11-30T10:00:00+08:00',
    source: 'FEISHU_PERSONAL_ATTENDANCE',
    failure_reason: null,
    last_attempt_at: '2026-11-30T10:00:00+08:00',
    last_success_at: '2026-11-30T10:00:00+08:00',
    daily: [],
    history: [],
  });

  const { unmount } = render(<PersonAttendanceRecords personId={7} />);
  expect(await screen.findByText('月度请假天数')).toBeVisible();
  expect(screen.getByText('0 天')).toBeVisible();
  expect(screen.getByText('月度加班总时长')).toBeVisible();
  expect(screen.getByText('0 小时')).toBeVisible();
  unmount();

  vi.mocked(hrApi.personAttendance).mockResolvedValueOnce({
    can_refresh: false,
    state: 'AVAILABLE',
    month: '2026-11',
    total_hours: '136.000',
    total_days: '17.000',
    raw_total_hours: '136',
    raw_total_days: '17',
    summary: {
      actual_days: '17',
      leave_days: '1.5',
      overtime_hours: '25.65',
    },
    read_at: '2026-11-30T10:00:00+08:00',
    source: 'FEISHU_PERSONAL_ATTENDANCE',
    failure_reason: null,
    last_attempt_at: '2026-11-30T10:00:00+08:00',
    last_success_at: '2026-11-30T10:00:00+08:00',
    daily: [],
    history: [],
  });

  render(<PersonAttendanceRecords personId={7} />);
  expect(await screen.findByText('1.5 天')).toBeVisible();
  expect(screen.getByText('25.65 小时')).toBeVisible();
});

it('displays 每日自动刷新 label for DAILY_REFRESH attendance history entries', async () => {
  vi.mocked(hrApi.personAttendance).mockResolvedValue({
    can_refresh: true,
    state: 'AVAILABLE',
    month: '2026-12',
    total_hours: '64.000',
    total_days: '8.000',
    raw_total_hours: '64',
    raw_total_days: '8',
    read_at: '2026-12-10T00:05:12+08:00',
    source: 'FEISHU_PERSONAL_ATTENDANCE',
    failure_reason: null,
    last_attempt_at: '2026-12-10T00:05:00+08:00',
    last_success_at: '2026-12-10T00:05:12+08:00',
    daily: [],
    history: [
      {
        read_at: '2026-12-10T00:05:12+08:00',
        total_hours: '64.000',
        total_days: '8.000',
        raw_total_hours: '64',
        raw_total_days: '8',
        source: 'FEISHU_PERSONAL_ATTENDANCE',
        read_mode: 'DAILY_REFRESH',
        version: 1,
        state: 'SUCCESS',
        is_original_snapshot: false,
        failure_reason: null,
        daily: [],
      },
    ],
  });

  render(<PersonAttendanceRecords personId={7} />);
  expect(await screen.findByText('每日自动刷新')).toBeVisible();
});
