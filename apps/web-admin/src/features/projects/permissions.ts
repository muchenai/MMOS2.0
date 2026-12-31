import { canEditField, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import type { Capabilities } from "./api";

export const PERMISSIONS_CHANGED_EVENT = "erp:permissions-changed";

/** The server alone decides operation eligibility. Missing values deny. */
export function canOperate(capabilities: Capabilities, code: string): boolean {
  return capabilities.operations?.[code] === true;
}

/** LEGACY keeps server object eligibility; GRANULAR also needs the current operation. */
export function canUseObjectAction(capabilities: Capabilities | undefined, code: string, granted: boolean): boolean {
  return granted && (!capabilities || capabilities.permissions_mode === "LEGACY" || canOperate(capabilities, code));
}

/** Only explicit LEGACY environments may use their existing coarse projections. */
export function hasBusinessAccess(capabilities: Capabilities, code: string): boolean {
  if (capabilities.permissions_mode !== "LEGACY") return canOperate(capabilities, code);
  if (capabilities.operations?.[code] !== undefined) return canOperate(capabilities, code);
  switch (code) {
    case "annotation.view_external_people": return capabilities.can_view_projects;
    case "annotation.verify_external_person":
    case "annotation.merge_external_people":
    case "annotation.split_external_person": return capabilities.operations?.["annotation.manage_external_people"] === true;
    case "organization.manage_operating_calendar": return capabilities.operations?.["annotation.manage_operating_sources"] === true;
    case "annotation.view_customers":
    case "annotation.create_customer":
    case "annotation.edit_customer":
    case "annotation.set_customer_status":
    case "annotation.delete_customer": return capabilities.manage_customers;
    case "annotation.view_available_requirements": return capabilities.can_view_projects;
    case "annotation.view_all_requirements":
    case "annotation.create_requirement": return capabilities.manage_all_projects;
    case "annotation.claim_requirement": return capabilities.can_view_projects && capabilities.person_id !== null;
    case "annotation.view_application":
    case "annotation.view_trial":
    case "annotation.view_project": return capabilities.can_view_projects;
    case "annotation.view_project_output_configuration": return capabilities.can_view_projects || capabilities.can_edit_projects || capabilities.manage_all_projects;
    case "annotation.manage_project_output_configuration": return capabilities.can_edit_projects || capabilities.manage_all_projects;
    case "annotation.direct_create_project": return capabilities.can_direct_create_project;
    case "annotation.view_acceptance":
    case "annotation.view_acceptance_history": return capabilities.can_view_projects;
    case "annotation.create_acceptance": return capabilities.can_view_projects && (capabilities.can_edit_projects || capabilities.manage_all_projects);
    case "annotation.view_settlement_summary":
    case "annotation.view_settlement_invoice":
    case "annotation.view_settlement_receipt":
    case "annotation.view_settlement_receivable": return capabilities.can_view_projects && capabilities.can_view_settlement;
    case "annotation.create_settlement_invoice": return capabilities.can_view_projects && capabilities.can_view_settlement && capabilities.can_manage_settlement;
    case "annotation.create_settlement_receipt":
    case "annotation.allocate_settlement_receipt": return capabilities.can_view_projects && capabilities.can_view_settlement && capabilities.can_record_receipt;
    case "hr.view_people":
    case "hr.view_people_dashboard":
    case "hr.create_person":
    case "hr.edit_person":
    case "hr.set_person_status": return capabilities.manage_people;
    case "hr.view_assignment_history":
    case "hr.change_primary_assignment": return capabilities.manage_assignments;
    case "organization.view_departments":
    case "organization.view_positions":
    case "organization.create_department":
    case "organization.edit_department":
    case "organization.reparent_department":
    case "organization.set_department_status":
    case "organization.create_position":
    case "organization.edit_position":
    case "organization.set_position_status": return capabilities.manage_organization;
    default: return false;
  }
}

/** Entry only. The trial list and each detail apply project-specific access. */
export function canEnterTrials(capabilities: Capabilities): boolean {
  return hasBusinessAccess(capabilities, "annotation.view_trial") || capabilities.can_view_member_trials === true;
}

export function canViewRequirements(capabilities: Capabilities): boolean {
  return hasBusinessAccess(capabilities, "annotation.view_available_requirements") || hasBusinessAccess(capabilities, "annotation.view_all_requirements");
}

export function canOpenCustomerManagement(capabilities: Capabilities): boolean {
  return hasBusinessAccess(capabilities, "annotation.view_customers") || hasBusinessAccess(capabilities, "annotation.create_customer");
}

export function canEditCustomerProfile(capabilities: Capabilities, access?: FieldAccessMap): boolean {
  return hasBusinessAccess(capabilities, "annotation.edit_customer") &&
    (canEditField(access, "customer_name") || canEditField(access, "requires_quotation_signing"));
}

export function canViewCustomerSummary(capabilities: Capabilities): boolean {
  return (capabilities.permissions_mode === "LEGACY" && capabilities.manage_all_projects)
    || ["annotation.view_project", "annotation.manage_all_projects", "annotation.view_acceptance", "annotation.approve_acceptance",
      "annotation.view_customer_contacts", "annotation.manage_customer_contacts",
      "annotation.view_customer_visits", "annotation.manage_customer_visits", "annotation.manage_project_customers"]
      .some(code => hasBusinessAccess(capabilities, code));
}

export const EMPTY_CAPABILITIES: Capabilities = {
  can_view_bank_accounts: false, finance_access: false,
  can_manage_project_signing: false, can_view_own_project_notifications: false, flow_revision: 1, can_view_settlement: false, can_manage_settlement: false, can_record_receipt: false,
  permissions_mode: "GRANULAR", operations: {}, person_id: null,
  can_pmo_ordinary_initiate: false, can_direct_create_project: false, can_edit_projects: false, can_view_projects: false,
  manage_all_projects: false, manage_customers: false, manage_people: false, manage_person_links: false,
  manage_organization: false, manage_assignments: false, manage_directory_sync: false, manage_position_costs: false,
  view_permission_management: false, manage_permission_management: false,
};

export const CAPABILITIES_CACHE_PREFIX = "mmos.capabilities.v1.";

function capabilitiesCacheKey(userId: number): string {
  return `${CAPABILITIES_CACHE_PREFIX}${userId}`;
}

export function readCachedCapabilities(userId: number): Capabilities | undefined {
  try {
    if (typeof window === "undefined") return undefined;
    const raw = window.sessionStorage.getItem(capabilitiesCacheKey(userId));
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as Partial<Capabilities> | null;
    if (
      !parsed ||
      typeof parsed !== "object" ||
      Array.isArray(parsed) ||
      typeof parsed.permissions_mode !== "string" ||
      !parsed.operations ||
      typeof parsed.operations !== "object"
    ) {
      return undefined;
    }
    return parsed as Capabilities;
  } catch {
    return undefined;
  }
}

export function writeCachedCapabilities(userId: number, data: Capabilities): void {
  try {
    if (typeof window === "undefined") return;
    window.sessionStorage.setItem(capabilitiesCacheKey(userId), JSON.stringify(data));
  } catch {
    // Ignore restricted/private-mode storage errors.
  }
}

export function clearCachedCapabilities(userId?: number): void {
  try {
    if (typeof window === "undefined") return;
    if (typeof userId === "number") {
      window.sessionStorage.removeItem(capabilitiesCacheKey(userId));
      return;
    }
    const keys: string[] = [];
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const key = window.sessionStorage.key(i);
      if (key && key.startsWith(CAPABILITIES_CACHE_PREFIX)) keys.push(key);
    }
    for (const key of keys) window.sessionStorage.removeItem(key);
  } catch {
    // Ignore restricted/private-mode storage errors.
  }
}
