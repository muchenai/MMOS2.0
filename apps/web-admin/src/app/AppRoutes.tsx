import { canViewSettlements } from "../features/part-time-settlements/access";
import { canReadScheduling } from "../features/personnel-scheduling/access";
import { legacyProjectPaymentPath, projectPaymentPath } from "../features/part-time-settlements/paths";
import { canSearchInvoiceFields, financeAllowed } from "../shared/finance/fieldAccess";
import { lazy, useEffect, type ReactNode } from "react";
import { PageState } from "@mmos/ui";
import type { Capabilities, Schema } from "../features/projects/api";
import { AccountPage } from "./AccountPage";
import { PersonalSettingsPage } from "./PersonalSettingsPage";
import BusinessPages from "../features/projects/BusinessPages";
import type { ApprovalDirectory } from "../features/hr/approvalSections";
import { RequirementsListLoading } from "../features/projects/RequirementListLoading";
import { hasBusinessAccess } from "../features/projects/permissions";
import { requirementSection } from "../features/projects/requirementSections";
import { canGroupFinanceApprovals, canViewFinanceApprovals } from "../features/finance-approvals/access";
import { canOpenRenewalManagement } from "../features/hr/permissions";
import { canAccessRecruitment } from "../features/recruitment/access";
import { canViewFinanceHome } from "../features/finance-home/access";
import {
  canViewAttendanceFusion,
  canViewCommissionLedgers,
  canOpenMonthlyTrial,
  canOpenPayslips,
  canViewMonthlyTrial,
  canViewPayrollEntities,
  canViewSalaryProfiles,
  canViewSocialSecurity,
  canViewSubsidyLedgers,
} from "../features/payroll/access";
import { attendanceBookmarkDestination, isRetiredAttendancePath } from "../features/attendance-month/navigation";

const CliPlanPage = lazy(() => import('../features/cli/CliPlanPage').then(module => ({ default: module.CliPlanPage })));
const CliAuthorizePage = lazy(() => import('../features/cli/CliAuthorizePage').then(module => ({ default: module.CliAuthorizePage })));
const CliDevicesPage = lazy(() => import('../features/cli/CliDevicesPage').then(module => ({ default: module.CliDevicesPage })));
const CliFilesPage = lazy(() => import('../features/cli/CliFilesPage').then(module => ({ default: module.CliFilesPage })));
const ScrollableListDemoPage = import.meta.env.DEV
  ? lazy(() => import("../features/layout-demo/ScrollableListDemoPage").then(module => ({ default: module.ScrollableListDemoPage })))
  : null;

const RecruitmentPage = lazy(() => import("../features/recruitment/RecruitmentPage"));
const BankingPage = lazy(() => import('../features/banking/BankingPage'));
const ProjectPeoplePage = lazy(() => import('../features/personnel-scheduling/ProjectPeoplePage'));
const PersonnelPoolPage = lazy(() => import('../features/personnel-scheduling/PersonnelPoolPage'));

const SystemStatusPage = lazy(() => import("../features/system-status/SystemStatusPage").then(module => ({ default: module.SystemStatusPage })));

const SecurityEventsPage = lazy(() =>
  import("../features/audit/SecurityEventsPage").then((module) => ({
    default: module.SecurityEventsPage,
  })),
);
const OutputAttendancePage = lazy(() => import("../features/output-attendance/OutputAttendancePage"));
const ContractsPage = lazy(() => import('../features/contracts/ContractsPage'));
const HrContractsWorkspace = lazy(() => import('../features/contracts/HrContractsWorkspace').then(module => ({ default: module.HrContractsWorkspace })));
const ContractRenewalsPage = lazy(() => import('../features/hr/ContractRenewalsPage'));
const ClosingPage = lazy(() => import('../features/payroll/closing/ClosingPage'));
const FundingPage = lazy(() => import('../features/payroll/funding/FundingPage'));
const ProfitCommissionsPage = lazy(() => import('../features/payroll/commissions/ProfitCommissionsPage'));
const PayrollCoveragePage = lazy(() => import('../features/payroll/coverage/PayrollCoveragePage'));
const PayslipsPage = lazy(() => import('../features/payroll/payslips/PayslipsPage'));
const MonthlySalaryTrialPage = lazy(() => import('../features/payroll/MonthlySalaryTrialPage'));
const PayrollEntitiesPage = lazy(() => import('../features/payroll/PayrollEntitiesPage'));
const PayrollProfilesPage = lazy(() => import('../features/payroll/PayrollProfilesPage'));
const SubsidiesWorkbenchPage = lazy(() => import('../features/payroll/SubsidiesWorkbenchPage'));
const AttendanceFusionPage = lazy(() => import('../features/payroll/AttendanceFusionPage'));
const CommissionsWorkbenchPage = lazy(() => import('../features/payroll/CommissionsWorkbenchPage'));
const SocialSecurityWorkbenchPage = lazy(() => import('../features/payroll/SocialSecurityWorkbenchPage'));
const PositionCostsPage = lazy(() => import('../features/position-costs/PositionCostsPage'));
const ProjectGroupSettings = lazy(() => import('../features/project-groups/ProjectGroupSettings'));
const TodoPage = lazy(() => import("../features/todos/TodoPage"));
const QuotationPage = lazy(() => import("../features/quotations/QuotationPage"));
const PermissionManagementPage = lazy(() => import("../features/permissions/PermissionManagementPage").then((module) => ({ default: module.PermissionManagementPage })));
const PartTimeSettlementsPage = lazy(() => import("../features/part-time-settlements/PartTimeSettlementsPage"));
const FinanceApprovalsPage = lazy(() => import("../features/finance-approvals/FinanceApprovalsPage"));
const OperationsWorkbench = lazy(() => import('../features/operations/OperationsWorkbench'));
const CompanyCalendarPage = lazy(() => import('../features/operations/CompanyCalendarPage').then(module => ({ default: module.CompanyCalendarPage })));
const SyncCenterPage = lazy(() => import('../features/organization-sync/SyncCenterPage').then(module => ({ default: module.SyncCenterPage })));

interface AppRoutesProps {
  path: string;
  user: Schema["SessionUser"];
  capabilities: Capabilities | null;
  capabilitiesLoading?: boolean;
  capabilitiesFailed: boolean;
  canReadAudit: boolean;
  approvalDirectory?: ApprovalDirectory;
  navigate: (path: string, options?: { replace?: boolean }) => void;
}

function ProjectPaymentRedirect({ to, navigate }: { to: string; navigate: AppRoutesProps['navigate'] }) {
  useEffect(() => {
    const search = new URLSearchParams(window.location.search);
    const source = search.get('return_to');
    if (source && /^\/finance\/part-time-settlements(?:[?#]|$)/.test(source)) {
      search.set('return_to', source.replace('/finance/part-time-settlements', projectPaymentPath));
    }
    const query = search.toString();
    navigate(to + (query ? '?' + query : '') + window.location.hash, { replace: true });
  }, [to, navigate]);
  return <PageState state="loading" />;
}

function PageRedirect({ to, navigate }: { to: string; navigate: AppRoutesProps['navigate'] }) {
  useEffect(() => { navigate(to, { replace: true }); }, [to, navigate]);
  return <PageState state="loading" />;
}

export function AppRoutes({
  path,
  user,
  capabilities,
  capabilitiesLoading,
  capabilitiesFailed,
  canReadAudit,
  approvalDirectory,
  navigate,
}: AppRoutesProps): ReactNode {
  if (path === '/project-personnel') {
    return <PageRedirect to="/project-people?view=directory" navigate={navigate} />;
  }
  if (path === '/project-people' || path === '/project-intern-pool') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    const canReadSchedule = canReadScheduling(capabilities);
    const canViewDirectory = capabilities.can_view_projects;
    const canReadPerson = hasBusinessAccess(capabilities, 'hr.view_people');
    if (path === '/project-intern-pool') return canReadSchedule
      ? <PersonnelPoolPage key={user.id} navigate={navigate} canReadPerson={canReadPerson} /> : <PageState state="forbidden" />;
    return canReadSchedule || canViewDirectory
      ? <ProjectPeoplePage key={user.id} navigate={navigate} canReadPerson={canReadPerson} canReadSchedule={canReadSchedule} canViewDirectory={canViewDirectory} />
      : <PageState state="forbidden" />;
  }
  const legacyPayment = legacyProjectPaymentPath(path);
  const allApprovalsScope = path === '/finance/approvals' && new URLSearchParams(window.location.search).get('scope') === 'all';
  if (legacyPayment || path === projectPaymentPath || path.startsWith(projectPaymentPath + '/') || path === '/finance/approvals') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    if (canViewSettlements(capabilities)) {
      if (legacyPayment) return <ProjectPaymentRedirect to={legacyPayment} navigate={navigate} />;
      if (path !== '/finance/approvals') return <PartTimeSettlementsPage key={`project-payment:${user.id}`} path={path} capabilities={capabilities} navigate={navigate} />;
      if (!(allApprovalsScope && canViewFinanceApprovals(capabilities)) && (canGroupFinanceApprovals(capabilities) || !canViewFinanceApprovals(capabilities))) return <ProjectPaymentRedirect to={projectPaymentPath} navigate={navigate} />;
    }
    if (legacyPayment) return <PageState state="forbidden" />;
  }
  if (path === '/finance') return <PageRedirect to="/?tab=finance" navigate={navigate} />;
  if (path === '/finance/banking') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return financeAllowed(capabilities) && capabilities.operations?.['annotation.view_bank_accounts'] === true ? <BankingPage key={`banking:${user.id}`} capabilities={capabilities} /> : <PageState state="forbidden" />;
  }
  if (/^\/recruitment-requests(?:\/|$)/.test(path)) {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return canAccessRecruitment(capabilities)
      ? <RecruitmentPage key={`recruitment:${user.id}`} path={path} navigate={navigate} />
      : <PageState state="forbidden" />;
  }
  if (/^\/finance\/approvals(?:\/|$)/.test(path)) {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return financeAllowed(capabilities) && canViewFinanceApprovals(capabilities) ? <FinanceApprovalsPage key={`finance-approvals:${user.id}`} path={path} capabilities={capabilities} navigate={navigate} /> : <PageState state="forbidden" />;
  }
  if (/^\/todos(?:\/|$)/.test(path)) return <TodoPage
    path={path} navigate={navigate}
    canManageSigning={capabilities ? capabilities.can_manage_project_signing === true : undefined}
    canViewInvoiceTasks={capabilities ? financeAllowed(capabilities) && hasBusinessAccess(capabilities, "annotation.view_project") && hasBusinessAccess(capabilities, "annotation.view_settlement_invoice") && capabilities.finance_fields?.invoice?.status?.read === "full" : undefined}
    canSearchInvoiceTasks={canSearchInvoiceFields(capabilities?.finance_fields?.invoice)}
    permissionsLoading={capabilitiesLoading}
    canProcessInvoices={Boolean(financeAllowed(capabilities) && capabilities && hasBusinessAccess(capabilities, "annotation.create_settlement_invoice"))}
  />;
  if (path === '/' || /^\/workbench(?:\/|$)/.test(path)) return <OperationsWorkbench path={path} navigate={navigate} capabilities={capabilities}
    canViewPeopleDashboard={capabilities ? hasBusinessAccess(capabilities, 'hr.view_people_dashboard') : capabilitiesFailed ? false : null}
    canViewFinanceHome={capabilities ? canViewFinanceHome(capabilities) : capabilitiesFailed ? false : null} />;
  if (path === '/company-calendar') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return <CompanyCalendarPage canManage={hasBusinessAccess(capabilities, 'organization.manage_operating_calendar')} />;
  }
  if (path === '/contracts') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return financeAllowed(capabilities) ? <ContractsPage key={`contracts:${user.id}:${JSON.stringify(capabilities.contracts)}`}
      capabilities={capabilities} /> : <PageState state="forbidden" />;
  }
  if (path === '/hr/contracts') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    const canViewOnboarding = hasBusinessAccess(capabilities, "hr.view_onboarding_cases");
    const canReadHistory = hasBusinessAccess(capabilities, "hr.view_employmentcontract");
    const canViewTemplates = hasBusinessAccess(capabilities, "hr.view_contract_templates");
    const canManageTemplates = hasBusinessAccess(capabilities, "hr.manage_contract_templates");
    const canDispatchContracts = hasBusinessAccess(capabilities, "hr.dispatch_contracts");
    const canAddHistorical = hasBusinessAccess(capabilities, "hr.add_employmentcontract");
    const canViewCertTemplates = hasBusinessAccess(capabilities, "hr.view_certificate_templates");
    const canManageCertTemplates = hasBusinessAccess(capabilities, "hr.manage_certificate_templates");
    const canIssueCertificates = hasBusinessAccess(capabilities, "hr.issue_certificates");
    const canManageSchoolDocs = hasBusinessAccess(capabilities, "hr.manage_school_documents");
    if (
      !canViewOnboarding &&
      !canReadHistory &&
      !canViewTemplates &&
      !canDispatchContracts &&
      !canViewCertTemplates &&
      !canIssueCertificates &&
      !canManageSchoolDocs
    ) {
      return <PageState state="forbidden" />;
    }
    return (
      <HrContractsWorkspace
        key={`hr-contracts:${user.id}`}
        navigate={navigate}
        canViewOnboarding={canViewOnboarding}
        canReadHistory={canReadHistory}
        canViewTemplates={canViewTemplates}
        canManageTemplates={canManageTemplates}
        canDispatchContracts={canDispatchContracts}
        canAddHistorical={canAddHistorical}
        canViewCertTemplates={canViewCertTemplates}
        canManageCertTemplates={canManageCertTemplates}
        canIssueCertificates={canIssueCertificates}
        canManageSchoolDocs={canManageSchoolDocs}
      />
    );
  }
  if (path === '/hr/renewals') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return canOpenRenewalManagement(capabilities) ? <ContractRenewalsPage key={user.id}
      canManage={hasBusinessAccess(capabilities, "hr.change_employmentcontract")}
      canViewOriginal={hasBusinessAccess(capabilities, "hr.view_employmentcontract_original")}
      canDispatchContracts={hasBusinessAccess(capabilities, "hr.dispatch_contracts")} /> : <PageState state="forbidden" />;
  }
  if (/^\/directory-sync(?:\/|$)/.test(path)) {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return path === "/directory-sync" && (hasBusinessAccess(capabilities, "integration.view_sync") || hasBusinessAccess(capabilities, "integration.configure_hr_approvals"))
      ? <SyncCenterPage capabilities={capabilities} navigate={navigate} />
      : <PageState state="forbidden" />;
  }
  if (path === '/position-costs') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return financeAllowed(capabilities) && (capabilities.position_costs?.view_position_costs === true || capabilities.position_costs?.view_current_position_cost_summary === true) ? <PositionCostsPage capabilities={capabilities} /> : <PageState state="forbidden" />;
  }
  if (path === '/payroll/entities') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return canViewPayrollEntities(capabilities) ? <PayrollEntitiesPage key={`payroll-entities:${user.id}`} /> : <PageState state="forbidden" />;
  }
  if (path === '/payroll/profiles') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return canViewSalaryProfiles(capabilities) ? <PayrollProfilesPage key={`payroll-profiles:${user.id}`} /> : <PageState state="forbidden" />;
  }
  if (['/payroll/closing', '/payroll/funding', '/payroll/profit-commissions', '/payroll/coverage', '/payroll/payslips'].includes(path)) {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    const op = (s: string) => capabilities.operations?.[s] === true;
    const pages: Record<string, ReactNode> = {
      '/payroll/closing': canViewMonthlyTrial(capabilities) && <ClosingPage key={user.id} capabilities={capabilities} />,
      '/payroll/funding': (op('payroll.view_funding_estimates') || op('payroll.export_salary_approval_attachment')) && <FundingPage key={user.id} capabilities={capabilities} />,
      '/payroll/profit-commissions': op('payroll.view_profit_commissions') && <ProfitCommissionsPage key={user.id} capabilities={capabilities} />,
      '/payroll/coverage': (op('payroll.view_housing_fund') || op('payroll.view_intern_liability')) && <PayrollCoveragePage key={user.id} capabilities={capabilities} />,
      '/payroll/payslips': canOpenPayslips(capabilities) && <PayslipsPage key={user.id} capabilities={capabilities} />,
    };
    return pages[path] || <PageState state="forbidden" />;
  }
  if (path === '/payroll/monthly-trial') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return canOpenMonthlyTrial(capabilities) ? <MonthlySalaryTrialPage key={user.id} capabilities={capabilities} /> : <PageState state="forbidden" />;
  }
  if (path === '/payroll/subsidies') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return canViewSubsidyLedgers(capabilities) ? (
      <SubsidiesWorkbenchPage key={`payroll-subsidies:${user.id}`} search={window.location.search} />
    ) : (
      <PageState state="forbidden" />
    );
  }
  if (path === '/payroll/attendance-fusion') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return canViewAttendanceFusion(capabilities) ? (
      <AttendanceFusionPage key={`payroll-attendance-fusion:${user.id}`} navigate={navigate} />
    ) : (
      <PageState state="forbidden" />
    );
  }
  if (path === '/payroll/commissions') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return canViewCommissionLedgers(capabilities) ? (
      <CommissionsWorkbenchPage key={`payroll-commissions:${user.id}`} search={window.location.search} />
    ) : (
      <PageState state="forbidden" />
    );
  }
  if (path === '/payroll/social-security') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return canViewSocialSecurity(capabilities) ? (
      <SocialSecurityWorkbenchPage key={`payroll-social-security:${user.id}`} search={window.location.search} />
    ) : (
      <PageState state="forbidden" />
    );
  }
  if (path === '/project-group-settings') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return <ProjectGroupSettings capabilities={capabilities} />;
  }
  if (isRetiredAttendancePath(path)) {
    const destination = attendanceBookmarkDestination(path, window.location.search, window.location.hash);
    return <PageRedirect to={destination} navigate={navigate} />;
  }
  if (path === "/output-attendance" || /^\/(outputs|attendance)(?:\/|$)/.test(path)) {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return <OutputAttendancePage path={path} navigate={navigate} capabilities={capabilities} />;
  }
  const cliPlan = /^\/cli\/plans\/([^/]+)$/.exec(path);
  if (cliPlan) return <CliPlanPage key={`${user.id}:${cliPlan[1]}`} planId={cliPlan[1]} navigate={navigate} />;
  if (path === '/cli/authorize') {
    const requestId = new URLSearchParams(window.location.search).get('request_id') ?? '';
    return <CliAuthorizePage key={requestId} user={user} requestId={requestId} navigate={navigate} />;
  }
  if (path === '/cli/devices') return <CliDevicesPage navigate={navigate} />;
  if (path === '/cli/files') return <CliFilesPage navigate={navigate} />;
  if (import.meta.env.DEV && path === "/dev/scrollable-list" && ScrollableListDemoPage) return <ScrollableListDemoPage />;
  if (path === "/account") return <AccountPage user={user} navigate={navigate} />;
  if (path === "/settings") return <PersonalSettingsPage />;
  if (path === "/system-status") {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return capabilities.operations?.["iam.view_system_status"] === true ? <SystemStatusPage key={`runtime:${user.id}`} capabilities={capabilities} navigate={navigate} /> : <PageState state="forbidden" />;
  }
  if (path === "/audit") {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return canReadAudit ? <SecurityEventsPage /> : <PageState state="forbidden" />;
  }
  if (/^\/quotations(?:\/|$)/.test(path)) {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return (capabilities.permissions_mode === "LEGACY" ? capabilities.can_view_projects : capabilities.operations?.["annotation.view_quotation"]) ? <QuotationPage path={path} navigate={navigate} /> : <PageState state="forbidden" />;
  }
  if (path === "/permissions") {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return capabilities.view_permission_management
      ? <PermissionManagementPage key={`permissions:${user.id}`} canManage={Boolean(capabilities.manage_permission_management)} canDiagnose={capabilities.operations?.["iam.diagnose_object_permissions"] === true} permissionsMode={capabilities.permissions_mode} navigate={navigate} />
      : <PageState state="forbidden" />;
  }

  const isBusinessRoute = (/^\/hr\/candidates(?:\/\d+)?$/.test(path) || path === "/hr/onboarding-materials" || /^\/hr\/onboarding(?:\/\d+)?$/.test(path)) ||
    /^\/finance\/(?:customers|billing-applications)(?:\/|$)/.test(path) ||
    /^\/(projects|requirements|applications|trials|acceptances|acceptance-groups|billing-applications|finance-groups|invoices|receipts|customers|people|external-people|hr-approvals|personnel-changes|organization)(\/|$)/.test(
      path,
    );
  if (isBusinessRoute) {
    if (!capabilities) {
      const section = requirementSection(path);
      if (section && !capabilitiesFailed) return <RequirementsListLoading fixedStatus={section.status} />;
      return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    }
    return (
      <BusinessPages
        path={path}
        capabilities={capabilities}
        navigate={navigate}
        userId={user.id}
        approvalDirectory={approvalDirectory}
      />
    );
  }
  return <PageState state="forbidden" />;
}
