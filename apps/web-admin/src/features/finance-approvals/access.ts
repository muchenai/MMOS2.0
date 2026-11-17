import { financeAllowed, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import type { Capabilities } from "../projects/api";
import { canOperate } from "../projects/permissions";

export const canViewFinanceApprovals = (capabilities: Capabilities) => financeAllowed(capabilities) && canOperate(capabilities, "integration.view_finance_approval");
export const canReadFinanceApprovals = (capabilities: Capabilities) => canViewFinanceApprovals(capabilities) && canOperate(capabilities, "integration.read_finance_approval");
export const canGroupFinanceApprovals = (capabilities: Capabilities) => capabilities.finance_fields?.finance_approval?.approval_type?.read === "full";
export const canSearchFinanceApprovals = (access: FieldAccessMap | undefined) => ["project_code", "project_name", "source_instance_code", "source_approval_code", "serial_number", "reason"].some(key => access?.[key]?.read === "full");
