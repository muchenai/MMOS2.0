import type { Capabilities } from "../projects/api";
import { canOperate } from "../projects/permissions";

export const canViewFinanceApprovals = (capabilities: Capabilities) => canOperate(capabilities, "integration.view_finance_approval");
export const canReadFinanceApprovals = (capabilities: Capabilities) => canViewFinanceApprovals(capabilities) && canOperate(capabilities, "integration.read_finance_approval");
