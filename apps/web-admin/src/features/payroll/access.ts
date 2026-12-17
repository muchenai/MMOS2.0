import type { Capabilities } from '../projects/api';

function hasOp(capabilities: Capabilities | null | undefined, code: string): boolean {
  return capabilities?.operations?.[code] === true;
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
