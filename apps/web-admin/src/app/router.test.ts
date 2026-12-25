import { describe, expect, it } from "vitest";
import { activeNavigationKey, normalizePath } from "./router";

describe("application paths", () => {
  it.each([
    ["/login", "/"],
    ["/projects/12", "/projects"],
    ["/requirements/8", "/requirements"],
    ["/requirements/available", "/requirements"],
    ["/requirements/applying", "/requirements"],
    ["/requirements/claimed", "/requirements"],
    ["/requirements/offline", "/requirements"],
    ["/personnel-changes/9", "/people"],
    ["/applications/new", "/applications"],
    ["/applications/3", "/applications"],
    ["/trials/3", "/trials"],
    ["/quotations", "/quotations"],
    ["/acceptances", "/acceptances"],
    ["/invoices", "/invoices"],
    ["/workbench/cash", "/workbench/cash"],
    ["/workbench/cash/", "/workbench/cash"],
    ["/workbench", "/"],
    ["/workbench/reports/7", "/"],
    ["/workbench/sources", "/"],
  ])("maps %s to %s", (path, expected) => {
    expect(activeNavigationKey(normalizePath(path))).toBe(expected);
  });
});

it.each(['/outputs/projects/12', '/outputs/projects/12/people/hash', '/outputs/jobs/3', '/attendance', '/attendance/month-changes/3', '/attendance/submissions/3', '/output-attendance'])('keeps the combined menu active for %s', path => {
  expect(activeNavigationKey(path)).toBe('/output-attendance');
});

it("maps legacy customer links to finance", () => {
  expect(normalizePath("/customers")).toBe("/finance/customers");
  expect(normalizePath("/customers/")).toBe("/finance/customers");
  expect(activeNavigationKey("/finance/customers")).toBe("/finance/customers");
  expect(activeNavigationKey("/finance/customers/7")).toBe("/finance/customers");
});

it.each([
  ['/hr-approvals/probation', '/hr-approvals/types/PROBATION_CONVERSION'],
  ['/hr-approvals/transfer', '/hr-approvals/types/POSITION_TRANSFER'],
  ['/hr-approvals/resignation', '/hr-approvals/types/RESIGNATION'],
  ['/hr-approvals/types/REMOTE_WORK', '/hr-approvals/types/REMOTE_WORK'],
  ['/hr-approvals/onboarding', '/hr-approvals'],
])('selects the current HR approval menu for %s', (path, expected) => {
  expect(activeNavigationKey(path)).toBe(expected);
});

it.each(['/cli/devices', '/cli/files', '/cli/authorize', '/cli/plans/plan-123'])(
  'keeps 我的账号 menu active for %s',
  path => {
    expect(activeNavigationKey(path)).toBe('/account');
  },
);
