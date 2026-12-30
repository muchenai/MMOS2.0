import { financeAllowed } from '../../shared/finance/fieldAccess';
import type { Capabilities } from '../projects/api';

function hasOp(capabilities: Capabilities | null | undefined, code: string): boolean {
  return capabilities?.operations?.[code] === true;
}

export function canViewCostGradeStandards(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_cost_grade_standards')
    || hasOp(capabilities, 'payroll.manage_cost_grade_standards');
}

export function canManageCostGradeStandards(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.manage_cost_grade_standards');
}

export function canViewCostGradeMappings(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_cost_grade_mappings')
    || hasOp(capabilities, 'payroll.manage_cost_grade_standards');
}

export function canPublishCostGradeReevaluation(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.publish_cost_grade_reevaluation');
}

export function canMaintainCostGradeRates(capabilities: Capabilities | null | undefined): boolean {
  return financeAllowed(capabilities) && hasOp(capabilities, 'payroll.maintain_cost_grade_rates');
}

export function canRetryPositionCostRecalculation(capabilities: Capabilities | null | undefined): boolean {
  return financeAllowed(capabilities) && (
    capabilities?.position_costs?.retry_position_cost_recalculation === true
    || hasOp(capabilities, 'payroll.retry_position_cost_recalculation')
  );
}

export function canViewLegacyPositionCosts(capabilities: Capabilities | null | undefined): boolean {
  return financeAllowed(capabilities) && (
    capabilities?.position_costs?.view_position_costs === true
    || capabilities?.position_costs?.view_current_position_cost_summary === true
  );
}

export function canOpenCostGradeCenter(capabilities: Capabilities | null | undefined): boolean {
  return canViewLegacyPositionCosts(capabilities)
    || canViewCostGradeStandards(capabilities)
    || canViewCostGradeMappings(capabilities);
}

export function canViewPayrollEntities(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_payroll_entities');
}

export function canManagePayrollEntities(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.manage_payroll_entities');
}

export function canViewSalaryProfiles(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_salary_profiles');
}

export function canManageSalaryProfiles(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.manage_salary_profiles');
}

export function canChangePayrollBankCard(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.change_payroll_bank_card');
}

export function canManageSpecialCostPlans(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.manage_special_cost_plans');
}

export function canExportSensitivePayroll(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.export_sensitive_payroll');
}

export function canViewMonthlyTrial(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_monthly_salary_trial');
}

export function canOpenTaxFiling(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.prepare_tax_filing')
    || hasOp(capabilities, 'payroll.export_tax_filing');
}

export function canOpenMonthlyTrial(capabilities: Capabilities | null | undefined): boolean {
  return canViewMonthlyTrial(capabilities) || canOpenTaxFiling(capabilities);
}

export function canOpenPayslips(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_payslips')
    || hasOp(capabilities, 'payroll.manage_payslips')
    || hasOp(capabilities, 'payroll.export_payslips')
    || hasOp(capabilities, 'payroll.view_payslip_summary')
    || hasOp(capabilities, 'payroll.export_salary_bank');
}

export function canViewAttendanceFusion(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_attendance_fusion');
}

export function canManageAttendanceFusion(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.manage_attendance_fusion');
}

export function canViewSubsidyLedgers(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_subsidy_ledgers');
}

export function canManageSubsidyLedgers(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.manage_subsidy_ledgers');
}

export function canViewCommissionLedgers(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_commission_ledgers');
}

export function canManageCommissionLedgers(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.manage_commission_ledgers');
}

export function canViewSocialSecurity(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.view_social_security');
}

export function canManageSocialSecurity(capabilities: Capabilities | null | undefined): boolean {
  return hasOp(capabilities, 'payroll.manage_social_security');
}
