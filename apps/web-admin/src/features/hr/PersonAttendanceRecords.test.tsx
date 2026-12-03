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
  expect(screen.getAllByText(/attendance_duration_unmapped/).length).toBeGreaterThanOrEqual(2);
  expect(screen.getAllByText(/0\.125（原值 0\.125125）/).length).toBeGreaterThanOrEqual(2);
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
