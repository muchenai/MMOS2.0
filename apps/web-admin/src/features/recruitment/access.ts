import type { Capabilities } from "../projects/api";
import { hasBusinessAccess } from "../projects/permissions";

const RECRUITMENT_OPERATIONS = [
  "hr.view_recruitment_requests",
  "hr.submit_recruitment_request",
  "hr.review_recruitment_request",
  "hr.assign_recruitment_request",
  "hr.retry_recruitment_request",
] as const;

export const canAccessRecruitment = (capabilities: Capabilities) =>
  RECRUITMENT_OPERATIONS.some(operation => hasBusinessAccess(capabilities, operation));
