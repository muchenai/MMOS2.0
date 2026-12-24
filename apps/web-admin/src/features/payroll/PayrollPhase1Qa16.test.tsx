import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AttendanceFusionPage } from './AttendanceFusionPage';
import CommissionsWorkbenchPage from './CommissionsWorkbenchPage';
import { PayrollCardSwitchModal } from './PayrollCardSwitchModal';
import { PayrollProfileDetailDrawer } from './PayrollProfileDetailDrawer';
import { PayrollProfilesPage } from './PayrollProfilesPage';
import SubsidiesWorkbenchPage from './SubsidiesWorkbenchPage';
import {
  SENSITIVE_AUDIT_ACTION_LABELS,
  validateChineseBankName,
  validatePersonIdNumber,
} from './presentation';

const get = vi.fn();
const post = vi.fn();
const put = vi.fn();

vi.mock('../../shared/api/client', () => ({
  AUTH_EXPIRED_EVENT: 'erp:auth-expired',
  csrfCookie: () => 'test-csrf-token',
  erpApi: {
    GET: (...args: unknown[]) => get(...args),
    POST: (...args: unknown[]) => post(...args),
    PUT: (...args: unknown[]) => put(...args),
  },
}));

function ok<T>(data: T) {
  return { data, error: undefined, response: new Response(null, { status: 200 }) };
}

describe('Payroll Phase 1 QA 16 Fixes', () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
    put.mockReset();
  });

  it('PRO-02 & PRO-03 & PRO-05: validates bank names, ID numbers, and maps Phase 2 audit action labels', () => {
    expect(validateChineseBankName('ccvvce')).toMatch(/银行名称/);
    expect(validateChineseBankName('CMB')).toMatch(/银行名称/);
    expect(validateChineseBankName('招商银行')).toBeNull();
    expect(validateChineseBankName('中国建设银行（重庆分行）')).toBeNull();

    expect(validatePersonIdNumber('asdfgh')).toMatch(/身份证件号格式无效/);
    expect(validatePersonIdNumber('500101 19950101 1234')).toMatch(/不可包含空格/);
    expect(validatePersonIdNumber('50010119950101123X')).toBeNull();
    expect(validatePersonIdNumber('H12345678')).toBeNull();
    expect(validatePersonIdNumber('A123456(7)')).toBeNull();

    expect(SENSITIVE_AUDIT_ACTION_LABELS.TAX_FILING_CONFIRMED).toBe('报税申报确认');
    expect(SENSITIVE_AUDIT_ACTION_LABELS.TAX_FILING_DOWNLOADED).toBe('下载报税申报底表');
    expect(SENSITIVE_AUDIT_ACTION_LABELS.STATUTORY_CONFIRM).toBe('确认个税与公积金导入入账');
    expect(SENSITIVE_AUDIT_ACTION_LABELS['payslip.export.download']).toBe('下载工资条/发薪明细');
  });

  it('PRO-01 & PRO-02: PayrollCardSwitchModal uses plain Chinese copy and blocks gibberish bank name', async () => {
    const onSwitched = vi.fn();
    render(
      <PayrollCardSwitchModal
        open
        personId={101}
        personName="张三"
        cards={[]}
        entrypoint="PAYROLL_PROFILE"
        onClose={vi.fn()}
        onSwitched={onSwitched}
      />,
    );

    expect(
      screen.getByText(/切换后将自动停用旧发薪卡并启用新卡，确保员工始终仅有一张当前发薪卡/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/原子事务/)).not.toBeInTheDocument();

    const bankInput = screen.getByPlaceholderText(/请选择或输入中文银行名称/);
    const cardInput = screen.getByPlaceholderText(/请输入新发薪卡完整卡号/);
    const reasonInput = screen.getByPlaceholderText(/员工挂失补办新招商银行卡/);

    fireEvent.change(bankInput, { target: { value: 'ccvvce' } });
    fireEvent.change(cardInput, { target: { value: '6222021234567890123' } });
    fireEvent.change(reasonInput, { target: { value: '入职绑定' } });
    fireEvent.click(screen.getByRole('button', { name: '确认切换发薪卡' }));

    expect(await screen.findByText(/银行名称/)).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it('PRO-04/09, PRO-06, PRO-07, PRO-08: PayrollProfilesPage filters LEAVING, explains conflicts, hides SHA256 jargon, and toggles probation fields', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/entities/options') {
        return Promise.resolve(
          ok({ items: [{ id: 1, code: 'MUCHEN', name: '沐晨', taxpayer_id: '', region_note: '', is_enabled: true }] }),
        );
      }
      if (path === '/api/v1/payroll/cost-grade-catalog') {
        return Promise.resolve(ok({ items: [] }));
      }
      if (path === '/api/v1/payroll/profiles/person-options') {
        return Promise.resolve(
          ok({
            items: [
              {
                person_id: 201,
                employee_no: 'EMP201',
                name: '新人甲',
                employment_status: 'EMPLOYED',
                employment_type: 'FULL_TIME',
                department_name: '标注部',
                position_name: '专员',
                default_salary_line: 'PROJECT',
                default_payroll_entity_id: 1,
                default_p_unit: 'MONTH',
                default_a_unit: 'MONTH',
                default_m_unit: 'MONTH',
                probation_start_date: null,
              },
            ],
          }),
        );
      }
      if (path === '/api/v1/payroll/profiles') {
        return Promise.resolve(
          ok({
            can_manage: true,
            can_change_bank_card: true,
            can_manage_special_cost: true,
            can_export_sensitive: true,
            total: 0,
            offset: 0,
            limit: 20,
            items: [],
          }),
        );
      }
      return Promise.resolve(ok({}));
    });

    render(<PayrollProfilesPage />);

    // PRO-07: 同日冲突待核页签展示明确说明
    fireEvent.click(await screen.findByRole('tab', { name: '同日冲突待核' }));
    expect(
      await screen.findByText(/同一员工在同一生效日存在多条薪资变动时，需在此人工确认生效顺序/),
    ).toBeInTheDocument();

    // PRO-08: 敏感导出弹窗不再出现 SHA256 指纹 / 不可变 黑话
    fireEvent.click(screen.getByRole('button', { name: '受控导出' }));
    expect(await screen.findByText(/本次导出将记录操作人、导出原因与审计日志/)).toBeInTheDocument();
    expect(screen.queryByText(/SHA256/)).not.toBeInTheDocument();
    expect(screen.queryByText(/不可变/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '取 消' }));

    // PRO-04/09: 新建薪资档案弹窗默认关闭「是否试用期」时隐藏 4 个试用期字段，开启后联动展示
    fireEvent.click(screen.getByRole('button', { name: '新建薪资档案' }));
    await screen.findByText(/新建个人薪资档案/);
    expect(screen.queryByText('试用折算比例')).not.toBeInTheDocument();
    expect(screen.queryByText('实习抵扣试用天数')).not.toBeInTheDocument();

    const probationSwitch = screen.getByRole('switch', { name: '是否试用期' });
    fireEvent.click(probationSwitch);
    expect(await screen.findByText('试用折算比例')).toBeInTheDocument();
    expect(screen.getByText('试用期月数')).toBeInTheDocument();
    expect(screen.getByText('预计转正日期')).toBeInTheDocument();
    expect(screen.getByText('实习抵扣试用天数')).toBeInTheDocument();
  });

  it('PRO-03, PRO-04/09, PRO-08: PayrollProfileDetailDrawer toggles version probation fields and removes Fernet/SHA256 jargon', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/profiles/{person_id}') {
        return Promise.resolve(
          ok({
            id: 1,
            person_id: 101,
            employee_no: 'EMP101',
            person_name: '张三',
            employment_status: 'EMPLOYED',
            employment_type: 'FULL_TIME',
            department_name: '标注部',
            position_name: '专员',
            payroll_entity_id: 1,
            payroll_entity_name: '沐晨',
            payroll_entity_current_name: '沐晨',
            payroll_entity_enabled: true,
            tax_type: 'WAGES_SALARIES',
            salary_line: 'PROJECT',
            position_grade: 'P1',
            default_performance_plan: '',
            is_probation: false,
            probation_ratio: '0.8000',
            probation_months: null,
            probation_end_date: null,
            pm_guaranteed_performance: null,
            pm_guaranteed_until: null,
            retention_subsidy_active: false,
            retention_subsidy_amount: '0.00',
            retention_subsidy_effective_month: null,
            retention_subsidy_cancelled_month: null,
            retention_subsidy_note: '',
            id_number_masked: null,
            has_id_number: false,
            version: 1,
            as_of: '2026-12-23',
            as_of_version: {
              id: 10,
              version_no: 1,
              effective_from: '2026-12-01',
              effective_to: null,
              change_type: 'INITIAL',
              status: 'ACTIVE',
              conflict_group_date: null,
              sort_order: 1,
              payroll_entity_id: 1,
              payroll_entity_name: '沐晨',
              payroll_entity_current_name: '沐晨',
              payroll_entity_enabled: true,
              tax_type: 'WAGES_SALARIES',
              salary_line: 'PROJECT',
              p_amount: '5000.00',
              p_unit: 'MONTH',
              a_amount: '0.00',
              a_unit: 'MONTH',
              m_amount: '0.00',
              m_unit: 'MONTH',
              is_probation: false,
              probation_ratio: '0.8000',
              probation_months: null,
              probation_end_date: null,
              intern_probation_offset_days: 0,
              position_grade: 'P1',
              default_performance_plan: '',
              pm_guaranteed_performance: null,
              pm_guaranteed_until: null,
              approval_ref: '',
              reason: '',
              cost_label_snapshot: 'A级',
              created_by_name: '测试员',
              created_at: '2026-12-01T00:00:00Z',
            },
            conflict_dates: [],
            versions: [],
            line_segments: [],
            current_card: null,
            bank_cards: [],
            card_change_logs: [],
            cost_grade: {
              effective_label: 'A级',
              standard_label: 'A级',
              source_mode: 'AUTO_STANDARD',
              special_plan_id: null,
              special_plan_name: null,
              special_effective_from: null,
              special_effective_to: null,
              daily_rate: '200.00',
            },
            special_cost_plans: [],
            cost_grade_logs: [],
            can_manage: true,
            can_change_bank_card: true,
            can_manage_special_cost: true,
            can_export_sensitive: true,
            created_at: '2026-12-01T00:00:00Z',
            updated_at: '2026-12-01T00:00:00Z',
          }),
        );
      }
      if (path === '/api/v1/payroll/entities/options') {
        return Promise.resolve(
          ok({ items: [{ id: 1, code: 'MUCHEN', name: '沐晨', taxpayer_id: '', region_note: '', is_enabled: true }] }),
        );
      }
      if (path === '/api/v1/payroll/cost-grade-catalog') {
        return Promise.resolve(ok({ items: [] }));
      }
      if (path === '/api/v1/payroll/sensitive-audit') {
        return Promise.resolve(ok({ items: [] }));
      }
      return Promise.resolve(ok({}));
    });

    render(
      <PayrollProfileDetailDrawer
        personId={101}
        entities={[{ id: 1, code: 'MUCHEN', name: '沐晨', taxpayer_id: '', region_note: '', is_enabled: true }]}
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />,
    );
    await screen.findByText(/个人薪资档案 · 张三/);

    // PRO-03: 切换到「发薪卡与证件脱敏」打开证件号弹窗，不显示 Fernet 黑话并拦截乱码
    fireEvent.click(screen.getByRole('tab', { name: '发薪卡与证件脱敏' }));
    fireEvent.click(await screen.findByRole('button', { name: '录入身份证号（密文）' }));
    const idInput = await screen.findByPlaceholderText(/加密保存，列表默认隐藏出生日期/);
    expect(screen.queryByText(/Fernet/)).not.toBeInTheDocument();
    fireEvent.change(idInput, { target: { value: 'asdfgh' } });
    fireEvent.click(screen.getByRole('button', { name: /确\s*定|加密保存/ }));
    expect(await screen.findByText(/身份证件号格式无效/)).toBeInTheDocument();
    expect(put).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '取 消' }));

    // PRO-04/09: 打开「新增薪资变动」弹窗，按「是否试用期」联动显隐
    fireEvent.click(await screen.findByRole('button', { name: '新增薪资变动' }));
    await screen.findByText(/新增薪资变动版本/);
    expect(screen.queryByText('试用折算比例')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('switch'));
    expect(await screen.findByText('试用折算比例')).toBeInTheDocument();
    expect(screen.getByText('实习抵扣试用天数')).toBeInTheDocument();
  });

  it('SUB-01: SubsidiesWorkbenchPage shows 200/month standard in internship stat and hides internal candidate ID column', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/subsidies/overview') {
        return Promise.resolve(
          ok({
            month: '2026-12',
            can_manage: true,
            special_active_count: 1,
            special_pending_review_count: 0,
            referral_count: 0,
            referral_blocking_count: 0,
            internship_active_count: 3,
            internship_expiring_count: 0,
            internship_monthly_standard: '200.00',
            minor_language_active_count: 1,
            retention_qualified_count: 2,
            retention_pending_confirm_count: 0,
            training_subsidy_count: 1,
            last_special_sync_at: null,
          }),
        );
      }
      if (path === '/api/v1/payroll/subsidies/training') {
        return Promise.resolve(
          ok({
            month: '2026-12',
            total: 1,
            items: [
              {
                candidate_id: 9991,
                candidate_name: '候选人王小明',
                person_id: 501,
                employee_no: 'EMP501',
                subsidy_amount: '150.00',
                subsidy_days: 3,
                assessment_result: 'PASS',
                assessment_note: '合格',
                subsidy_eligible: true,
                training_status: 'COMPLETED',
                converted_at: '2026-12-10T00:00:00Z',
              },
            ],
          }),
        );
      }
      return Promise.resolve(ok({ month: '2026-12', total: 0, items: [] }));
    });

    render(<SubsidiesWorkbenchPage />);
    expect(await screen.findByText(/标准 ¥200\.00\/月/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /培训补贴明细/ }));
    expect(await screen.findByText('候选人王小明')).toBeInTheDocument();
    expect(screen.queryByText('候选人ID')).not.toBeInTheDocument();
    expect(screen.queryByText('9991')).not.toBeInTheDocument();
  });

  it('ATT-01 & ATT-02: AttendanceFusionPage avoids contradictory baseline guidance when sealed and formats decimals uniformly', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/attendance-fusion/overview') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            cycle_id: 1,
            status: 'SEALED',
            version: 3,
            required_work_days: '21.00',
            calendar_ready: true,
            calendar_missing_days: [],
            last_precheck_at: '2026-12-04T09:00:00+08:00',
            blocking_issue_count: 0,
            warning_issue_count: 0,
            baseline_frozen_at: null,
            baseline_mode: 'MANUAL',
            pending_late_review_count: 0,
            sealed_at: '2026-12-09T10:00:00+08:00',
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
            cycle_status: 'SEALED',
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
      if (path === '/api/v1/payroll/attendance-fusion/rows') {
        return Promise.resolve(
          ok({
            month: '2026-11',
            total: 1,
            items: [
              {
                person_id: 301,
                employee_no: 'EMP20260000301',
                person_name: '考勤员甲',
                employment_status: 'EMPLOYED',
                salary_line: 'PROJECT',
                required_work_days: '21.00',
                project_attendance_days: '20.500',
                discarded_project_attendance_days: '0.000',
                feishu_workday_days: '0.000',
                feishu_overtime_hours: '0.00',
                converted_overtime_days: '0.0000',
                total_attendance_days: '20.500',
                effective_overtime_days: '0.0000',
                leave_annual_days: '0.000',
                leave_comp_off_days: '0.000',
                leave_sick_days: '0.000',
                leave_personal_days: '0.000',
                leave_statutory_days: '0.000',
                project_performance_amount: '0.00',
                project_extra_amount: '0.00',
                cross_line_reward_retained: false,
                line_segments: [],
                project_details: [],
                feishu_details: {},
              },
            ],
          }),
        );
      }
      return Promise.resolve(ok({}));
    });

    render(<AttendanceFusionPage />);
    expect(await screen.findByText('已锁定')).toBeInTheDocument();
    expect(screen.getByText('应出勤 21 天')).toBeInTheDocument();

    // ATT-01: 已锁定状态下，Tab 2 不再提示点击已隐藏的「保存初版快照」按钮
    fireEvent.click(screen.getByRole('tab', { name: '项目出勤核对' }));
    expect(await screen.findByText('当前月份已锁定，未单独留存核对基准')).toBeInTheDocument();
    expect(screen.queryByText(/请点击右上角/)).not.toBeInTheDocument();

    // ATT-02: Tab 4 汇总表天数列统一最多 2 位小数并去掉冗余尾零
    fireEvent.click(screen.getByRole('tab', { name: '月度考勤汇总表' }));
    await waitFor(() => expect(screen.getByText('考勤员甲')).toBeInTheDocument());
    expect(screen.queryByText('0.0000')).not.toBeInTheDocument();
    expect(screen.queryByText('21.00')).not.toBeInTheDocument();
    expect(screen.getByText('0 / 0 / 0 / 0 / 0')).toBeInTheDocument();
  });

  it('COM-02: CommissionsWorkbenchPage replaces MAX(...) formula jargon with plain Chinese', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/commissions/overview') {
        return Promise.resolve(
          ok({
            month: '2026-12',
            capabilities: { can_view: true, can_manage: true },
            active_batch: null,
            batches: [],
            has_final_results: false,
            last_calculated_at: null,
            total_finance_commission: '0.00',
            total_final_commission: '0.00',
            guarantee_hit_count: 0,
            guarantee_no_project_count: 0,
            positive_pm_count: 0,
            loss_alert_count: 0,
            pm_loss_total_closing: '0.00',
          }),
        );
      }
      if (path === '/api/v1/payroll/commissions/batches') {
        return Promise.resolve(ok({ month: '2026-12', items: [] }));
      }
      if (path === '/api/v1/payroll/commissions/results') {
        return Promise.resolve(
          ok({ month: '2026-12', batch: null, has_final_results: false, total: 0, items: [], import_rows: [] }),
        );
      }
      if (path === '/api/v1/payroll/commissions/pm-losses') {
        return Promise.resolve(ok({ month: '2026-12', total: 0, items: [] }));
      }
      if (path === '/api/v1/payroll/commissions/positive-pm-pool') {
        return Promise.resolve(ok({ month: '2026-12', total: 0, items: [] }));
      }
      return Promise.resolve(ok({}));
    });

    render(<CommissionsWorkbenchPage />);
    fireEvent.click(await screen.findByRole('tab', { name: /PM历史亏损台账/ }));
    expect(
      await screen.findByText(/期末待抵扣结余 = 期初 \+ 本月新增 − 本月抵扣，最低为 0。/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/MAX\(/)).not.toBeInTheDocument();
  });
});
